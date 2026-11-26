"""
Greengrass V2 client-device test: device -> Greengrass core -> AWS IoT Core.

1. Asks the cloud which Greengrass core vehicle0 is associated with 
2. Connects to that core's local MQTT broker over TLS
3. Subscribes to vehicle/0/result and publishes to vehicle/emission/data
"""
import json
import time
from awscrt import io
from awsiot import mqtt_connection_builder
from awsiot.greengrass_discovery import DiscoveryClient
from awscrt import mqtt

REGION = "us-east-2"
THING = "vehicle0"
CERT = "certs/vehicle0/vehicle0.cert.pem"
KEY = "certs/vehicle0/vehicle0.private.pem"
ROOT_CA = "keys/AmazonRootCA1.pem"
PUB_TOPIC = "vehicle/emission/data"
SUB_TOPIC = "vehicle/0/result"

# --- Discovery ---
tls_opts = io.TlsContextOptions.create_client_with_mtls_from_path(CERT, KEY)
tls_opts.override_default_trust_store_from_path(None, ROOT_CA)
tls_ctx = io.ClientTlsContext(tls_opts)
event_loop_group = io.EventLoopGroup(1)
resolver = io.DefaultHostResolver(event_loop_group)
bootstrap = io.ClientBootstrap(event_loop_group, resolver)

discovery = DiscoveryClient(bootstrap, io.SocketOptions(), tls_ctx, REGION)
response = discovery.discover(THING).result(20)
print("Discovery succeeded. Groups found:", len(response.gg_groups))


# --- Connect to the core ---
def connect_to_core(resp):
    for group in resp.gg_groups:
        ca_bytes = "\n".join(group.certificate_authorities).encode("utf-8")
        for core in group.cores:
            for info in core.connectivity:
                print(f"Trying core {core.thing_arn} at {info.host_address}:{info.port}")
                try:
                    conn = mqtt_connection_builder.mtls_from_path(
                        endpoint=info.host_address,
                        port=info.port,
                        cert_filepath=CERT,
                        pri_key_filepath=KEY,
                        ca_bytes=ca_bytes,
                        client_id=THING,
                        clean_session=False,
                        keep_alive_secs=30,
                    )
                    conn.connect().result(15)
                    print("Connected to core at", info.host_address)
                    return conn
                except Exception as e:
                    print("  failed:", e)
    raise SystemExit("Could not connect to any core endpoint")


connection = connect_to_core(response)


def on_message(topic, payload, dup, qos, retain, **kwargs):
    print(f"RECEIVED on {topic}: {payload.decode()}")


# QoS 1 = 1 (at least once)
connection.subscribe(SUB_TOPIC, mqtt.QoS.AT_LEAST_ONCE, on_message)[0].result(10)
print("Subscribed to", SUB_TOPIC)

for i in range(3):
    msg = json.dumps({"device_id": "0", "data": {"vehicle_CO2": 100 + i}})
    connection.publish(PUB_TOPIC, msg, mqtt.QoS.AT_LEAST_ONCE)[0].result(10)
    print("Published:", msg)
    time.sleep(1)

print("Waiting 20s for any messages... (publish to vehicle/0/result from the IoT console now)")
time.sleep(20)
connection.disconnect().result(10)
print("Done")