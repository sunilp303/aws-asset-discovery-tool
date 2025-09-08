# AWS Organization Asset Inventory

A comprehensive Python script that discovers and inventories AWS resources across your entire AWS Organization using the AWSControlTowerExecution role. The script generates a detailed CSV report of all cloud assets including servers, databases, load balancers, applications, and networking components.

## Features

- **Organization-Wide Scanning**: Automatically discovers all active accounts in your AWS Organization
- **Multi-Region Support**: Scans across 7 predefined regions
- **Parallel Processing**: Concurrent scanning for improved performance
- **Comprehensive Asset Discovery**: Covers 10+ AWS service types
- **Tag Extraction**: Automatically fetches Team and Owner tags
- **Detailed Reporting**: Exports to CSV with complete asset metadata

## Supported AWS Services

| Service | Asset Type | Details Captured |
|---------|------------|------------------|
| EC2 | Server | Instance details, OS, MAC address, IPs |
| Application Load Balancer | ALB | DNS names, target groups |
| Network Load Balancer | NLB | DNS names, target groups |
| Classic Load Balancer | CLB | DNS names, listeners |
| RDS Instances | Database | Engine version, endpoints |
| RDS Clusters (Aurora) | Database Cluster | Engine version, endpoints |
| Lambda Functions | Application | Runtime, VPC configuration |
| API Gateway (REST) | API GTW | Endpoints, deployment details |
| API Gateway (HTTP) | API GTW | Endpoints, routes |
| NAT Gateways | NAT GTW | IP addresses, VPC details |
| Internet Gateways | IGW | Attachment details |
| S3 Buckets | Storage | Bucket policies, regions |

## Regions Scanned

The script scans these regions by default:
- `us-east-1` (N. Virginia)
- `us-west-2` (Oregon)
- `eu-west-1` (Ireland)
- `eu-central-1` (Frankfurt)
- `ap-southeast-1` (Singapore)
- `ap-northeast-2` (Seoul)
- `ca-central-1` (Canada)

## CSV Output Format

The generated CSV includes these columns:

| Column | Description | Example |
|--------|-------------|---------|
| Asset Type | Type of AWS resource | Server, ALB, Database, etc. |
| IT Department | Value from 'Team' tag | DevOps, Engineering, etc. |
| Asset ID/ARN | Full AWS ARN | arn:aws:ec2:us-east-1:123456789012:instance/i-1234567890abcdef0 |
| Asset Name/Hostname | Resource name from tags or ID | web-server-prod, api-gateway-staging |
| IP Address | Private/Public IP or endpoint | 10.0.1.100, api.example.com |
| MAC Address | Network interface MAC (EC2 only) | 02:42:ac:11:00:02 |
| Operating System Version | OS/Engine version | Windows, Linux, mysql 8.0.35 |
| Technical Owner | Value from 'Owner' tag | john.doe@company.com |
| Account ID | AWS Account ID | 123456789012 |
| Region | AWS Region | us-east-1 |

## Prerequisites

### 1. AWS Organization Setup
- Must be run from the AWS Organizations **management account**
- AWS Control Tower should be enabled (for AWSControlTowerExecution role)

### 2. Required IAM Permissions

#### Management Account Permissions
The user/role running the script needs:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": [
        "organizations:ListAccounts",
        "sts:AssumeRole",
        "sts:GetCallerIdentity"
      ],
      "Resource": "*"
    }
  ]
}
```

#### AWSControlTowerExecution Role (in each member account)
This role must exist in all member accounts with these permissions:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": [
        "ec2:Describe*",
        "elasticloadbalancing:Describe*",
        "rds:Describe*",
        "rds:ListTagsForResource",
        "apigateway:GET",
        "apigateway:GetTags", 
        "lambda:ListFunctions",
        "lambda:ListTags",
        "s3:ListAllMyBuckets",
        "s3:GetBucketLocation",
        "s3:GetBucketTagging"
      ],
      "Resource": "*"
    }
  ]
}
```

#### Trust Relationship for AWSControlTowerExecution
```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Principal": {
        "AWS": "arn:aws:iam::MANAGEMENT-ACCOUNT-ID:root"
      },
      "Action": "sts:AssumeRole"
    }
  ]
}
```

### 3. Python Dependencies

```bash
pip install boto3
```

## Installation & Usage

### 1. Clone or Download
```bash
# Download the script
wget https://example.com/aws_organization_asset_inventory.py
# or copy the script content to a local file
```

### 2. Configure AWS Credentials
```bash
# Option 1: AWS CLI
aws configure

# Option 2: Environment Variables
export AWS_ACCESS_KEY_ID=your_access_key
export AWS_SECRET_ACCESS_KEY=your_secret_key
export AWS_DEFAULT_REGION=us-east-1

# Option 3: IAM Role (if running on EC2)
# No configuration needed
```

### 3. Run the Script
```bash
python aws_organization_asset_inventory.py
```

## Configuration Options

Edit these variables in the `main()` function:

```python
# AWS Profile (None for default credentials)
AWS_PROFILE = None  # or "your-profile-name"

# Output filename (None for auto-generated timestamp)
OUTPUT_FILE = None  # or "custom_filename.csv"

# Execution role name in member accounts
EXECUTION_ROLE_NAME = 'AWSControlTowerExecution'

# Number of concurrent scanning threads
MAX_WORKERS = 20
```

## Sample Output

```bash
AWS Organization Asset Inventory
==================================================
Execution Role: AWSControlTowerExecution
Max Concurrent Workers: 20
Master Account ID: 123456789012
Regions to scan: us-east-1, us-west-2, eu-west-1, eu-central-1, ap-southeast-1, ap-northeast-2, ca-central-1
Found 25 active accounts in organization

Starting parallel scan of 175 account-region combinations...
    Scanning account 123456789012, region us-east-1
    Scanning account 234567890123, region us-west-2
    ...

Scanning S3 buckets for 25 accounts...
Asset discovery completed in 45.67 seconds

Organization asset inventory exported to: aws_organization_asset_inventory_20240904_143022.csv
Total assets found: 1,247

Asset Summary:
  ALB: 23
  Application: 156
  Database: 45
  Database Cluster: 12
  IGW: 15
  NAT GTW: 8
  NLB: 5
  Server: 342
  Storage: 156

Account Summary:
  123456789012: 89
  234567890123: 156
  345678901234: 203
  ...

Region Summary:
  us-east-1: 456
  us-west-2: 234
  eu-west-1: 123
  ...
```

## Performance Guidelines

| Organization Size | Expected Runtime | Recommended MAX_WORKERS |
|-------------------|------------------|-------------------------|
| Small (5-10 accounts) | 30-60 seconds | 10-15 |
| Medium (20-50 accounts) | 2-5 minutes | 15-25 |
| Large (100+ accounts) | 5-15 minutes | 20-30 |

## Tagging Best Practices

For optimal results, ensure your AWS resources are tagged with:

```
Team = <department_name>     # Maps to IT Department column
Owner = <technical_owner>    # Maps to Technical Owner column  
Name = <resource_name>       # Used for Asset Name/Hostname
```

## Troubleshooting

### Common Issues

1. **"Error assuming role in account"**
   - Verify AWSControlTowerExecution role exists in the target account
   - Check trust relationship includes your management account
   - Ensure role has required permissions

2. **"Error getting organization accounts"**
   - Verify you're running from the management account
   - Check Organizations service permissions
   - Ensure AWS Organizations is enabled

3. **"No credentials found"**
   - Configure AWS credentials using `aws configure`
   - Or set environment variables
   - Or ensure IAM role is attached (if running on EC2)

4. **Slow performance**
   - Reduce MAX_WORKERS if hitting API rate limits
   - Consider running during off-peak hours
   - Check network connectivity to AWS APIs

### Debug Mode

To enable detailed error logging, modify the exception handling blocks to print full stack traces:

```python
except Exception as e:
    import traceback
    print(f"Detailed error: {traceback.format_exc()}")
```

## Security Considerations

- **Least Privilege**: The AWSControlTowerExecution role should only have read permissions
- **Temporary Credentials**: Script uses temporary credentials when assuming roles
- **Audit Trail**: All API calls are logged in AWS CloudTrail
- **Data Sensitivity**: CSV output may contain sensitive information - handle appropriately

## Limitations

- **Rate Limits**: AWS API rate limits may affect large organizations
- **Region Coverage**: Only scans the 7 predefined regions
- **Service Coverage**: Doesn't cover all AWS services (can be extended)
- **Real-time**: Point-in-time snapshot, not real-time monitoring

## Extending the Script

To add new AWS services:

1. Create a new `get_<service>()` method following the existing pattern
2. Add the method call to `scan_account_region()`
3. Map to appropriate Asset Type in the method
4. Update the README documentation

Example for adding ECS clusters:

```python
def get_ecs_clusters(self, session, account_id, region):
    assets = []
    try:
        ecs = session.client('ecs', region_name=region)
        response = ecs.list_clusters()
        
        for cluster_arn in response['clusterArns']:
            # Get cluster details
            cluster_details = ecs.describe_clusters(clusters=[cluster_arn])
            cluster = cluster_details['clusters'][0]
            
            # Get tags
            tags_response = ecs.list_tags_for_resource(resourceArn=cluster_arn)
            tags = tags_response.get('tags', [])
            
            assets.append({
                'Asset Type': 'Container Cluster',
                'IT Department': self.get_tag_value(tags, 'Team'),
                'Asset ID/ARN': cluster_arn,
                'Asset Name/Hostname': cluster['clusterName'],
                'IP Address': '',
                'MAC Address': '',
                'Operating System Version': 'ECS',
                'Technical Owner': self.get_tag_value(tags, 'Owner'),
                'Account ID': account_id,
                'Region': region
            })
    except Exception as e:
        print(f"Error getting ECS clusters for account {account_id}, region {region}: {e}")
    
    return assets
```

## License

This script is provided as-is for educational and operational use. Please review and test thoroughly before using in production environments.

## Support

For issues or questions:
1. Check the troubleshooting section above
2. Review AWS documentation for the specific services
3. Verify IAM permissions and trust relationships
4. Test with a single account first before running organization-wide