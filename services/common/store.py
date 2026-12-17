"""Key-value access over logical tables. Every item is {pk, sk, d: <JSON string>}."""
import gzip, json, os

TABLES = ("delay_stats", "timetable", "departures")


class LocalStore:
    def __init__(self, path=None):
        self.data = {t: {} for t in TABLES}
        if path and os.path.exists(path):
            with gzip.open(path, "rt") as f:
                for t, rows in json.load(f).items():
                    self.data[t] = {(pk, sk): v for pk, sk, v in rows}

    def put(self, table, pk, sk, value):
        self.data[table][(pk, sk)] = value

    def get_many(self, table, keys):
        return {k: self.data[table][k] for k in keys if k in self.data[table]}

    def put_all(self, local):
        """Replace the contents with another load."""
        self.data = {t: dict(rows) for t, rows in local.data.items()}

    def query(self, table, pk):
        return sorted((sk, v) for (p, sk), v in self.data[table].items() if p == pk)

    def save(self, path):
        with gzip.open(path, "wt") as f:
            json.dump({t: [[pk, sk, v] for (pk, sk), v in d.items()] for t, d in self.data.items()}, f)


class DynamoStore:
    def __init__(self, names=None):
        import boto3
        self.db = boto3.resource("dynamodb")
        self.names = names or {t: os.environ[t.upper()] for t in TABLES}

    def get_many(self, table, keys):
        name, out, keys = self.names[table], {}, list(dict.fromkeys(keys))
        for i in range(0, len(keys), 100):
            req = {name: {"Keys": [{"pk": p, "sk": s} for p, s in keys[i:i + 100]]}}
            while req:
                r = self.db.batch_get_item(RequestItems=req)
                for it in r["Responses"].get(name, []):
                    out[(it["pk"], it["sk"])] = json.loads(it["d"])
                req = r.get("UnprocessedKeys")
        return out

    def query(self, table, pk):
        from boto3.dynamodb.conditions import Key
        t, args, out = self.db.Table(self.names[table]), {"KeyConditionExpression": Key("pk").eq(pk)}, []
        while True:
            r = t.query(**args)
            out += [(it["sk"], json.loads(it["d"])) for it in r["Items"]]
            if "LastEvaluatedKey" not in r:
                return out
            args["ExclusiveStartKey"] = r["LastEvaluatedKey"]

    def put_all(self, local):
        """Replace the contents with another load. New rows are written first, then stale ones deleted."""
        if not all(local.data.values()):
            raise ValueError("refusing to load an empty table")
        for table, items in local.data.items():
            t = self.db.Table(self.names[table])
            with t.batch_writer() as w:
                for (pk, sk), v in items.items():
                    w.put_item(Item={"pk": pk, "sk": sk, "d": json.dumps(v, separators=(",", ":"))})
            args, stale = {"ProjectionExpression": "pk, sk"}, []
            while True:
                r = t.scan(**args)
                stale += [it for it in r["Items"] if (it["pk"], it["sk"]) not in items]
                if "LastEvaluatedKey" not in r:
                    break
                args["ExclusiveStartKey"] = r["LastEvaluatedKey"]
            with t.batch_writer() as w:
                for key in stale:
                    w.delete_item(Key=key)
