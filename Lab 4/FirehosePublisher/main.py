import json
import time
import traceback

import boto3
from awsiot.greengrasscoreipc.clientv2 import GreengrassCoreIPCClientV2
from awsiot.greengrasscoreipc.model import QOS

SUB_TOPIC = "vehicle/emission/data"
STREAM = "lab4-firehose"
REGION = "us-east-2"

firehose = boto3.client("firehose", region_name=REGION)
ipc_client = GreengrassCoreIPCClientV2()


def on_message(event):
    try:
        msg = json.loads(event.message.payload.decode("utf-8"))
        record = {"device_id": str(msg["device_id"]), "data": msg["data"]}
        firehose.put_record(
            DeliveryStreamName=STREAM,
            Record={"Data": (json.dumps(record) + "\n").encode("utf-8")},
        )
        print("Sent to Firehose:", record["device_id"])
    except Exception:
        traceback.print_exc()


def on_error(error):
    print("Stream error:", error)
    return False


ipc_client.subscribe_to_iot_core(
    topic_name=SUB_TOPIC,
    qos=QOS.AT_LEAST_ONCE,
    on_stream_event=on_message,
    on_stream_error=on_error,
)
print("Subscribed to", SUB_TOPIC)

while True:
    time.sleep(10)