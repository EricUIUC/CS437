# Import SDK packages
from AWSIoTPythonSDK.MQTTLib import AWSIoTMQTTClient
import time
import json
import pandas as pd

# ---------------- TODO 1: parameters ----------------
# Start/end device index. Keep it small (0-5) while testing.
device_st = 0
device_end = 5

# Path to the dataset. {} is replaced by the CSV number (0-4).
data_path = "vehicle{}.csv"

# Paths to the certificates created by test1.py
certificate_formatter = "certs/vehicle{}/vehicle{}.cert.pem"
key_formatter = "certs/vehicle{}/vehicle{}.private.pem"

# ---------------- TODO 2: broker address ----------------
ENDPOINT = "a1uazkg64n955v-ats.iot.us-east-2.amazonaws.com"
ROOT_CA = "./keys/AmazonRootCA1.pem"

PUBLISH_TOPIC = "vehicle/emission/data"
QOS = 1            # try 0 vs 1 for the checkpoint (AWS IoT has no QoS 2)
MAX_ROWS = 10      # rows sent per device per 's' press (protects the free tier). None = all rows
NUM_CSVS = 5       # you only have 5 vehicle CSV files


class MQTTClient:
    def __init__(self, device_id, cert, key):
        # For certificate based connection
        self.device_id = str(device_id)
        self.state = 0
        # Client ID matches the Thing name; must be unique per device
        self.client = AWSIoTMQTTClient("vehicle" + self.device_id)
        self.client.configureEndpoint(ENDPOINT, 8883)
        self.client.configureCredentials(ROOT_CA, key, cert)
        self.client.configureOfflinePublishQueueing(-1)  # Infinite offline Publish queueing
        self.client.configureDrainingFrequency(2)  # Draining: 2 Hz
        self.client.configureConnectDisconnectTimeout(10)  # 10 sec
        self.client.configureMQTTOperationTimeout(5)  # 5 sec
        self.client.onMessage = self.customOnMessage

    # TODO 3: show the received message
    def customOnMessage(self, message):
        print("client {} received payload {} from topic {}".format(
            self.device_id, message.payload.decode(), message.topic))

    # Callback attached directly to the subscription
    def customMessageCallback(self, client, userdata, message):
        self.customOnMessage(message)

    # Suback callback
    def customSubackCallback(self, mid, data):
        pass

    # Puback callback
    def customPubackCallback(self, mid):
        pass

    def publish(self, topic=PUBLISH_TOPIC):
        # Each device uses one of the 5 CSVs
        df = data[int(self.device_id) % NUM_CSVS]
        records = df.to_dict(orient="records")
        if MAX_ROWS is not None:
            records = records[:MAX_ROWS]

        for row in records:
            # device_id is included so the cloud knows who sent it and where to reply
            payload = json.dumps({"device_id": self.device_id, "data": row}, default=str)
            print(f"Publishing: {payload} to {topic}")
            self.client.publishAsync(topic, payload, QOS, ackCallback=self.customPubackCallback)
            time.sleep(0.05)  # small delay to simulate real-time publishing


print("Loading vehicle data...")
data = []
for i in range(NUM_CSVS):
    a = pd.read_csv(data_path.format(i))
    data.append(a)

print("Initializing MQTTClients...")
clients = []
for device_id in range(device_st, device_end):
    client = MQTTClient(device_id,
                        certificate_formatter.format(device_id, device_id),
                        key_formatter.format(device_id, device_id))
    client.client.connect()
    # Each device only listens on its OWN result topic 
    ok = client.client.subscribe("vehicle/{}/result".format(device_id), 1,
                                 client.customMessageCallback)
    print(f"vehicle{device_id} connected, subscribed={ok}")
    clients.append(client)


while True:
    print("send now? (s = send, d = disconnect)")
    x = input()
    if x == "s":
        for i, c in enumerate(clients):
            c.publish()

    elif x == "d":
        for c in clients:
            c.client.disconnect()
        print("All devices disconnected")
        exit()
    else:
        print("wrong key pressed")

    time.sleep(3)