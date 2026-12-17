import os
import aws_cdk as cdk
from stacks.fog_stack import FogStack

app = cdk.App()
FogStack(app, "FogModeStack", env=cdk.Environment(
    account=os.environ.get("CDK_DEFAULT_ACCOUNT"),
    region=os.environ.get("CDK_DEFAULT_REGION", "ap-south-1")))  # Mumbai: nearest to users; verify Bedrock model access here before Day 2
app.synth()
