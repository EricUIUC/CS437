import boto3
iot = boto3.client('iot', region_name='us-east-2')
print([p['policyName'] for p in iot.list_policies()['policies']])