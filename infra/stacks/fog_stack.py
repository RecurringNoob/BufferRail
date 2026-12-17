from pathlib import Path
from aws_cdk import (Annotations, Stack, Duration, RemovalPolicy, CfnOutput,
                     aws_dynamodb as ddb, aws_s3 as s3, aws_lambda as lam,
                     aws_apigatewayv2 as apigw, aws_apigatewayv2_integrations as integ,
                     aws_budgets as budgets, aws_logs as logs)
from constructs import Construct

ROOT = Path(__file__).resolve().parents[2]


def table(scope, id_, pk="pk", sk="sk", ttl=None):
    return ddb.Table(scope, id_, partition_key=ddb.Attribute(name=pk, type=ddb.AttributeType.STRING),
                     sort_key=ddb.Attribute(name=sk, type=ddb.AttributeType.STRING),
                     billing_mode=ddb.BillingMode.PAY_PER_REQUEST, time_to_live_attribute=ttl,
                     removal_policy=RemovalPolicy.DESTROY)  # hackathon: tear down cleanly


class FogStack(Stack):
    def __init__(self, scope: Construct, id: str, **kw):
        super().__init__(scope, id, **kw)

        self.lake = s3.Bucket(self, "DataLake", versioned=True, block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
                              removal_policy=RemovalPolicy.DESTROY, auto_delete_objects=True)
        self.delay_stats = table(self, "DelayStats")                 # T#<train> / S#<station>; C#/R# fallbacks
        self.timetable = table(self, "Timetable")                    # T#<train> / SEQ#<n>
        self.departures = table(self, "Departures")                  # ST#<station> / DEP#<hhmm>#<train>
        self.fog_state = table(self, "FogState", ttl="expires_at")   # CITY#<id> / TS#<valid time>

        layer_dir = ROOT / "build" / "layer"   # scripts/build_layer.sh puts NumPy here
        layers = [lam.LayerVersion(self, "NumpyLayer", code=lam.Code.from_asset(str(layer_dir)),
                                   compatible_runtimes=[lam.Runtime.PYTHON_3_12])] if (layer_dir / "python" / "numpy").is_dir() else []
        if not layers:  # an error annotation stops synth and deploy, but still allows destroy
            Annotations.of(self).add_error("NumPy layer is missing: run ./scripts/build_layer.sh from the repo root first")

        fn = lam.Function(self, "ApiFn", runtime=lam.Runtime.PYTHON_3_12, handler="api.handler.handler",
                          code=lam.Code.from_asset(str(ROOT / "services"), exclude=["**/__pycache__"]),
                          memory_size=1024, timeout=Duration.seconds(10), layers=layers,
                          tracing=lam.Tracing.ACTIVE, log_group=logs.LogGroup(self, "ApiLogs", retention=logs.RetentionDays.ONE_WEEK, removal_policy=RemovalPolicy.DESTROY),
                          environment={"DELAY_STATS": self.delay_stats.table_name, "TIMETABLE": self.timetable.table_name,
                                       "DEPARTURES": self.departures.table_name, "FOG_STATE": self.fog_state.table_name,
                                       "DATA_VERSION": "none"})
        for t in (self.delay_stats, self.timetable, self.departures, self.fog_state):
            t.grant_read_data(fn)   # one role, read-only; the pipeline gets its own write role later

        api = apigw.HttpApi(self, "Api", api_name="fog-mode",
                            cors_preflight=apigw.CorsPreflightOptions(allow_origins=["*"],  # TODO: lock to the Amplify origin
                                                                       allow_methods=[apigw.CorsHttpMethod.GET, apigw.CorsHttpMethod.POST],
                                                                       allow_headers=["content-type"]))
        integration = integ.HttpLambdaIntegration("ApiInt", fn)
        for path in ("/v1/stations", "/v1/replay"):
            api.add_routes(path=path, methods=[apigw.HttpMethod.GET], integration=integration)
        api.add_routes(path="/v1/health", methods=[apigw.HttpMethod.GET], integration=integration)
        api.add_routes(path="/v1/assess", methods=[apigw.HttpMethod.POST], integration=integration)

        email = self.node.try_get_context("budget_email")
        if email:  # budget alarm from the first deploy: cdk deploy -c budget_email=you@example.com
            budgets.CfnBudget(self, "Budget", budget=budgets.CfnBudget.BudgetDataProperty(
                budget_type="COST", time_unit="MONTHLY",
                budget_limit=budgets.CfnBudget.SpendProperty(amount=float(self.node.try_get_context("budget_usd") or 20), unit="USD")),
                notifications_with_subscribers=[budgets.CfnBudget.NotificationWithSubscribersProperty(
                    notification=budgets.CfnBudget.NotificationProperty(notification_type="ACTUAL", comparison_operator="GREATER_THAN",
                                                                         threshold=80, threshold_type="PERCENTAGE"),
                    subscribers=[budgets.CfnBudget.SubscriberProperty(subscription_type="EMAIL", address=email)])])

        CfnOutput(self, "ApiUrl", value=api.api_endpoint)
        for name, t in (("DelayStats", self.delay_stats), ("Timetable", self.timetable), ("Departures", self.departures)):
            CfnOutput(self, f"{name}Table", value=t.table_name)   # read by scripts/ingest.py --dynamo
        CfnOutput(self, "LakeBucket", value=self.lake.bucket_name)
