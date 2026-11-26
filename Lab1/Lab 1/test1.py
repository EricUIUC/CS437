import boto3
iot = boto3.client('iot', region_name='us-east-2')
print(iot.describe_endpoint(endpointType='iot:Data-ATS')['endpointAddress'])