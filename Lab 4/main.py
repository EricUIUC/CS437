"""
Greengrass component: com.example.EmissionProcessor

Subscribes (via Greengrass IPC) to vehicle/emission/data on AWS IoT Core,
keeps the maximum CO2 value seen per vehicle, and publishes the result to
that vehicle's OWN topic: vehicle/<device_id>/result
"""
import json
import time
import traceback

from awsiot.greengrasscoreipc.clientv2 import GreengrassCoreIPCClientV2
from awsiot.greengrasscoreipc.model import QOS

SUB_TOPIC = "vehicle/emission/data"
RESULT_TOPIC = "vehicle/{}/result"

# device_id -> max CO2 seen so far
max_co2 = {}

ipc_client = GreengrassCoreIPCClientV2()


def extract_co2(data):
    if "vehicle_CO2" in data:
        return float(data["vehicle_CO2"])
    for key, value in data.items():
        if "co2" in key.lower():
            return float(value)
    raise KeyError("no CO2 column found in " + str(list(data.keys())))


def process_emission(payload_bytes):
    msg = json.loads(payload_bytes.decode("utf-8"))
    device_id = str(msg["device_id"])
    co2 = extract_co2(msg["data"])

    current = max_co2.get(device_id)
    if current is None or co2 > current:
        max_co2[device_id] = co2

    result = {
        "device_id": device_id,
        "latest_co2": co2,
        "max_co2": max_co2[device_id],
    }
    return device_id, result


def on_message(event):
    try:
        payload = event.message.payload
        device_id, result = process_emission(payload)
        topic = RESULT_TOPIC.format(device_id)
        ipc_client.publish_to_iot_core(
            topic_name=topic,
            qos=QOS.AT_LEAST_ONCE,
            payload=json.dumps(result).encode("utf-8"),
        )
        print("Processed vehicle {} -> published {} to {}".format(device_id, result, topic))
    except Exception:
        traceback.print_exc()


def on_error(error):
    print("Stream error:", error)
    return False  # keep the subscription open


def on_closed():
    print("Stream closed")


ipc_client.subscribe_to_iot_core(
    topic_name=SUB_TOPIC,
    qos=QOS.AT_LEAST_ONCE,
    on_stream_event=on_message,
    on_stream_error=on_error,
    on_stream_closed=on_closed,
)
print("Subscribed to", SUB_TOPIC)

while True:
    time.sleep(10)