#!/usr/bin/env python3
"""
AWS Organizations Asset Inventory Script
Discovers and inventories AWS resources across all organization accounts using AWSControlTowerExecution role.
"""

import boto3
import csv
import json
from datetime import datetime
from botocore.exceptions import ClientError, NoCredentialsError
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
import time

class AWSOrganizationAssetInventory:
    def __init__(self, profile_name=None, execution_role_name='AWSControlTowerExecution'):
        """
        Initialize the AWS session and clients for organization-wide scanning
        
        Args:
            profile_name (str): AWS profile name (optional)
            execution_role_name (str): Role name to assume in member accounts
        """
        try:
            if profile_name:
                self.master_session = boto3.Session(profile_name=profile_name)
            else:
                self.master_session = boto3.Session()
            
            self.execution_role_name = execution_role_name
            self.regions = ["us-east-1", "us-west-2", "eu-west-1", "eu-central-1", 
                           "ap-southeast-1", "ap-northeast-2", "ca-central-1"]
            
            # Get master account info
            sts = self.master_session.client('sts')
            self.master_account_id = sts.get_caller_identity()['Account']
            
            print(f"Master Account ID: {self.master_account_id}")
            print(f"Regions to scan: {', '.join(self.regions)}")
            
        except NoCredentialsError:
            print("Error: AWS credentials not found. Please configure your credentials.")
            sys.exit(1)
    
    def get_organization_accounts(self):
        """Get all accounts in the organization"""
        try:
            org_client = self.master_session.client('organizations')
            accounts = []
            paginator = org_client.get_paginator('list_accounts')
            
            for page in paginator.paginate():
                for account in page['Accounts']:
                    if account['Status'] == 'ACTIVE':
                        accounts.append({
                            'Id': account['Id'],
                            'Name': account['Name'],
                            'Email': account['Email']
                        })
            
            print(f"Found {len(accounts)} active accounts in organization")
            return accounts
            
        except ClientError as e:
            print(f"Error getting organization accounts: {e}")
            # If not in master account or no org access, return current account only
            return [{'Id': self.master_account_id, 'Name': 'Current Account', 'Email': 'N/A'}]
    
    def assume_role_session(self, account_id, region):
        """Create a session by assuming role in the target account"""
        try:
            sts = self.master_session.client('sts')
            role_arn = f"arn:aws:iam::{account_id}:role/{self.execution_role_name}"
            
            response = sts.assume_role(
                RoleArn=role_arn,
                RoleSessionName=f"AssetInventory-{account_id}-{int(time.time())}"
            )
            
            credentials = response['Credentials']
            
            return boto3.Session(
                aws_access_key_id=credentials['AccessKeyId'],
                aws_secret_access_key=credentials['SecretAccessKey'],
                aws_session_token=credentials['SessionToken'],
                region_name=region
            )
            
        except ClientError as e:
            print(f"Error assuming role in account {account_id}: {e}")
            return None
    
    def get_tag_value(self, tags, key):
        """Extract tag value by key"""
        if not tags:
            return ""
        for tag in tags:
            if tag.get('Key', '').lower() == key.lower():
                return tag.get('Value', '')
        return ""
    
    def get_ec2_instances(self, session, account_id, region):
        """Get all EC2 instances for a specific account and region"""
        assets = []
        try:
            ec2 = session.client('ec2', region_name=region)
            response = ec2.describe_instances()
            
            for reservation in response['Reservations']:
                for instance in reservation['Instances']:
                    tags = instance.get('Tags', [])
                    
                    # Get OS information from platform details
                    os_version = ""
                    if 'Platform' in instance:
                        os_version = instance['Platform']  # Windows
                    else:
                        # For Linux instances, try to get from image description
                        try:
                            image_response = ec2.describe_images(ImageIds=[instance['ImageId']])
                            if image_response['Images']:
                                description = image_response['Images'][0].get('Description', '')
                                os_version = description.split()[0] if description else "Linux"
                        except:
                            os_version = "Linux"
                    
                    # Get MAC address from network interfaces
                    mac_address = ""
                    if instance.get('NetworkInterfaces'):
                        mac_address = instance['NetworkInterfaces'][0].get('MacAddress', '')
                    
                    instance_arn = f"arn:aws:ec2:{region}:{account_id}:instance/{instance['InstanceId']}"
                    
                    assets.append({
                        'Asset Type': 'Server',
                        'IT Department': self.get_tag_value(tags, 'Team'),
                        'Asset ID/ARN': instance_arn,
                        'Asset Name/Hostname': self.get_tag_value(tags, 'Name') or instance['InstanceId'],
                        'IP Address': instance.get('PrivateIpAddress', '') or instance.get('PublicIpAddress', ''),
                        'MAC Address': mac_address,
                        'Operating System Version': os_version,
                        'Technical Owner': self.get_tag_value(tags, 'Owner'),
                        'Account ID': account_id,
                        'Region': region
                    })
        except Exception as e:
            print(f"Error getting EC2 instances for account {account_id}, region {region}: {e}")
        
        return assets
    
    def get_load_balancers(self, session, account_id, region):
        """Get all Load Balancers for a specific account and region"""
        assets = []
        
        # Application/Network Load Balancers
        try:
            elbv2 = session.client('elbv2', region_name=region)
            response = elbv2.describe_load_balancers()
            
            for lb in response['LoadBalancers']:
                # Get tags for ALB/NLB
                try:
                    tags_response = elbv2.describe_tags(ResourceArns=[lb['LoadBalancerArn']])
                    tags = tags_response['TagDescriptions'][0]['Tags'] if tags_response['TagDescriptions'] else []
                except:
                    tags = []
                
                asset_type = 'ALB' if lb['Type'] == 'application' else 'NLB' if lb['Type'] == 'network' else 'GLB'
                
                assets.append({
                    'Asset Type': asset_type,
                    'IT Department': self.get_tag_value(tags, 'Team'),
                    'Asset ID/ARN': lb['LoadBalancerArn'],
                    'Asset Name/Hostname': lb['LoadBalancerName'],
                    'IP Address': lb.get('DNSName', ''),
                    'MAC Address': '',
                    'Operating System Version': '',
                    'Technical Owner': self.get_tag_value(tags, 'Owner'),
                    'Account ID': account_id,
                    'Region': region
                })
        except Exception as e:
            print(f"Error getting ALB/NLB for account {account_id}, region {region}: {e}")
        
        # Classic Load Balancers
        try:
            elb = session.client('elb', region_name=region)
            response = elb.describe_load_balancers()
            
            for lb in response['LoadBalancerDescriptions']:
                # Get tags for Classic LB
                try:
                    tags_response = elb.describe_tags(LoadBalancerNames=[lb['LoadBalancerName']])
                    tags = tags_response['TagDescriptions'][0]['Tags'] if tags_response['TagDescriptions'] else []
                except:
                    tags = []
                
                lb_arn = f"arn:aws:elasticloadbalancing:{region}:{account_id}:loadbalancer/{lb['LoadBalancerName']}"
                
                assets.append({
                    'Asset Type': 'CLB',
                    'IT Department': self.get_tag_value(tags, 'Team'),
                    'Asset ID/ARN': lb_arn,
                    'Asset Name/Hostname': lb['LoadBalancerName'],
                    'IP Address': lb.get('DNSName', ''),
                    'MAC Address': '',
                    'Operating System Version': '',
                    'Technical Owner': self.get_tag_value(tags, 'Owner'),
                    'Account ID': account_id,
                    'Region': region
                })
        except Exception as e:
            print(f"Error getting Classic LB for account {account_id}, region {region}: {e}")
        
        return assets
    
    def get_rds_instances(self, session, account_id, region):
        """Get all RDS instances and clusters for a specific account and region"""
        assets = []
        
        # RDS Instances
        try:
            rds = session.client('rds', region_name=region)
            response = rds.describe_db_instances()
            
            for db in response['DBInstances']:
                # Get tags for RDS instance
                try:
                    tags_response = rds.list_tags_for_resource(ResourceName=db['DBInstanceArn'])
                    tags = tags_response['TagList']
                except:
                    tags = []
                
                os_version = f"{db['Engine']} {db.get('EngineVersion', '')}"
                
                assets.append({
                    'Asset Type': 'Database',
                    'IT Department': self.get_tag_value(tags, 'Team'),
                    'Asset ID/ARN': db['DBInstanceArn'],
                    'Asset Name/Hostname': db['DBInstanceIdentifier'],
                    'IP Address': db.get('Endpoint', {}).get('Address', ''),
                    'MAC Address': '',
                    'Operating System Version': os_version,
                    'Technical Owner': self.get_tag_value(tags, 'Owner'),
                    'Account ID': account_id,
                    'Region': region
                })
        except Exception as e:
            print(f"Error getting RDS instances for account {account_id}, region {region}: {e}")
        
        # RDS Clusters (Aurora)
        try:
            response = rds.describe_db_clusters()
            
            for cluster in response['DBClusters']:
                # Get tags for RDS cluster
                try:
                    tags_response = rds.list_tags_for_resource(ResourceName=cluster['DBClusterArn'])
                    tags = tags_response['TagList']
                except:
                    tags = []
                
                os_version = f"{cluster['Engine']} {cluster.get('EngineVersion', '')}"
                
                assets.append({
                    'Asset Type': 'Database Cluster',
                    'IT Department': self.get_tag_value(tags, 'Team'),
                    'Asset ID/ARN': cluster['DBClusterArn'],
                    'Asset Name/Hostname': cluster['DBClusterIdentifier'],
                    'IP Address': cluster.get('Endpoint', ''),
                    'MAC Address': '',
                    'Operating System Version': os_version,
                    'Technical Owner': self.get_tag_value(tags, 'Owner'),
                    'Account ID': account_id,
                    'Region': region
                })
        except Exception as e:
            print(f"Error getting RDS clusters for account {account_id}, region {region}: {e}")
        
        return assets
    
    def get_api_gateways(self, session, account_id, region):
        """Get all API Gateways for a specific account and region"""
        assets = []
        
        # REST API Gateways
        try:
            apigw = session.client('apigateway', region_name=region)
            response = apigw.get_rest_apis()
            
            for api in response['items']:
                # Get tags for API Gateway
                try:
                    tags_response = apigw.get_tags(resourceArn=f"arn:aws:apigateway:{region}::/restapis/{api['id']}")
                    tags = [{'Key': k, 'Value': v} for k, v in tags_response.get('tags', {}).items()]
                except:
                    tags = []
                
                api_arn = f"arn:aws:apigateway:{region}::/restapis/{api['id']}"
                
                assets.append({
                    'Asset Type': 'API GTW',
                    'IT Department': self.get_tag_value(tags, 'Team'),
                    'Asset ID/ARN': api_arn,
                    'Asset Name/Hostname': api['name'],
                    'IP Address': f"https://{api['id']}.execute-api.{region}.amazonaws.com",
                    'MAC Address': '',
                    'Operating System Version': 'REST API',
                    'Technical Owner': self.get_tag_value(tags, 'Owner'),
                    'Account ID': account_id,
                    'Region': region
                })
        except Exception as e:
            print(f"Error getting REST API Gateway for account {account_id}, region {region}: {e}")
        
        # HTTP API Gateways
        try:
            apigwv2 = session.client('apigatewayv2', region_name=region)
            response = apigwv2.get_apis()
            
            for api in response['Items']:
                tags = [{'Key': k, 'Value': v} for k, v in api.get('Tags', {}).items()]
                api_arn = f"arn:aws:apigatewayv2:{region}::/apis/{api['ApiId']}"
                
                assets.append({
                    'Asset Type': 'API GTW',
                    'IT Department': self.get_tag_value(tags, 'Team'),
                    'Asset ID/ARN': api_arn,
                    'Asset Name/Hostname': api['Name'],
                    'IP Address': api.get('ApiEndpoint', ''),
                    'MAC Address': '',
                    'Operating System Version': 'HTTP API',
                    'Technical Owner': self.get_tag_value(tags, 'Owner'),
                    'Account ID': account_id,
                    'Region': region
                })
        except Exception as e:
            print(f"Error getting HTTP API Gateway for account {account_id}, region {region}: {e}")
        
        return assets
    
    def get_lambda_functions(self, session, account_id, region):
        """Get all Lambda functions for a specific account and region"""
        assets = []
        try:
            lambda_client = session.client('lambda', region_name=region)
            response = lambda_client.list_functions()
            
            for func in response['Functions']:
                # Get tags for Lambda function
                try:
                    tags_response = lambda_client.list_tags(Resource=func['FunctionArn'])
                    tags = [{'Key': k, 'Value': v} for k, v in tags_response.get('Tags', {}).items()]
                except:
                    tags = []
                
                assets.append({
                    'Asset Type': 'Application',
                    'IT Department': self.get_tag_value(tags, 'Team'),
                    'Asset ID/ARN': func['FunctionArn'],
                    'Asset Name/Hostname': func['FunctionName'],
                    'IP Address': '',
                    'MAC Address': '',
                    'Operating System Version': func['Runtime'],
                    'Technical Owner': self.get_tag_value(tags, 'Owner'),
                    'Account ID': account_id,
                    'Region': region
                })
        except Exception as e:
            print(f"Error getting Lambda functions for account {account_id}, region {region}: {e}")
        
        return assets
    
    def get_nat_gateways(self, session, account_id, region):
        """Get all NAT Gateways for a specific account and region"""
        assets = []
        try:
            ec2 = session.client('ec2', region_name=region)
            response = ec2.describe_nat_gateways()
            
            for nat in response['NatGateways']:
                tags = nat.get('Tags', [])
                nat_arn = f"arn:aws:ec2:{region}:{account_id}:natgateway/{nat['NatGatewayId']}"
                
                # Get IP addresses
                private_ip = ""
                public_ip = ""
                if nat.get('NatGatewayAddresses'):
                    addr = nat['NatGatewayAddresses'][0]
                    private_ip = addr.get('PrivateIp', '')
                    public_ip = addr.get('PublicIp', '')
                
                ip_address = public_ip or private_ip
                
                assets.append({
                    'Asset Type': 'NAT GTW',
                    'IT Department': self.get_tag_value(tags, 'Team'),
                    'Asset ID/ARN': nat_arn,
                    'Asset Name/Hostname': self.get_tag_value(tags, 'Name') or nat['NatGatewayId'],
                    'IP Address': ip_address,
                    'MAC Address': '',
                    'Operating System Version': '',
                    'Technical Owner': self.get_tag_value(tags, 'Owner'),
                    'Account ID': account_id,
                    'Region': region
                })
        except Exception as e:
            print(f"Error getting NAT Gateways for account {account_id}, region {region}: {e}")
        
        return assets
    
    def get_internet_gateways(self, session, account_id, region):
        """Get all Internet Gateways for a specific account and region"""
        assets = []
        try:
            ec2 = session.client('ec2', region_name=region)
            response = ec2.describe_internet_gateways()
            
            for igw in response['InternetGateways']:
                tags = igw.get('Tags', [])
                igw_arn = f"arn:aws:ec2:{region}:{account_id}:internet-gateway/{igw['InternetGatewayId']}"
                
                assets.append({
                    'Asset Type': 'IGW',
                    'IT Department': self.get_tag_value(tags, 'Team'),
                    'Asset ID/ARN': igw_arn,
                    'Asset Name/Hostname': self.get_tag_value(tags, 'Name') or igw['InternetGatewayId'],
                    'IP Address': '',
                    'MAC Address': '',
                    'Operating System Version': '',
                    'Technical Owner': self.get_tag_value(tags, 'Owner'),
                    'Account ID': account_id,
                    'Region': region
                })
        except Exception as e:
            print(f"Error getting Internet Gateways for account {account_id}, region {region}: {e}")
        
        return assets
    
    def get_s3_buckets(self, session, account_id):
        """Get all S3 buckets for a specific account (S3 is global)"""
        assets = []
        try:
            s3 = session.client('s3')
            response = s3.list_buckets()
            
            for bucket in response['Buckets']:
                # Get bucket region
                try:
                    location = s3.get_bucket_location(Bucket=bucket['Name'])
                    bucket_region = location['LocationConstraint'] or 'us-east-1'
                except:
                    bucket_region = 'us-east-1'
                
                # Get tags for S3 bucket
                try:
                    tags_response = s3.get_bucket_tagging(Bucket=bucket['Name'])
                    tags = tags_response.get('TagSet', [])
                except:
                    tags = []
                
                bucket_arn = f"arn:aws:s3:::{bucket['Name']}"
                
                assets.append({
                    'Asset Type': 'Storage',
                    'IT Department': self.get_tag_value(tags, 'Team'),
                    'Asset ID/ARN': bucket_arn,
                    'Asset Name/Hostname': bucket['Name'],
                    'IP Address': f"https://{bucket['Name']}.s3.amazonaws.com",
                    'MAC Address': '',
                    'Operating System Version': 'S3',
                    'Technical Owner': self.get_tag_value(tags, 'Owner'),
                    'Account ID': account_id,
                    'Region': bucket_region
                })
        except Exception as e:
            print(f"Error getting S3 buckets for account {account_id}: {e}")
        
        return assets
    
    def scan_account_region(self, account_id, region):
        """Scan a single account-region combination"""
        assets = []
        
        try:
            # Use master session for master account, assume role for others
            if account_id == self.master_account_id:
                session = self.master_session
            else:
                session = self.assume_role_session(account_id, region)
                if not session:
                    return assets
            
            print(f"    Scanning account {account_id}, region {region}")
            
            # Collect assets from all services
            assets.extend(self.get_ec2_instances(session, account_id, region))
            assets.extend(self.get_load_balancers(session, account_id, region))
            assets.extend(self.get_rds_instances(session, account_id, region))
            assets.extend(self.get_api_gateways(session, account_id, region))
            assets.extend(self.get_lambda_functions(session, account_id, region))
            assets.extend(self.get_nat_gateways(session, account_id, region))
            assets.extend(self.get_internet_gateways(session, account_id, region))
            
        except Exception as e:
            print(f"Error scanning account {account_id}, region {region}: {e}")
        
        return assets
    
    def scan_account_s3(self, account_id):
        """Scan S3 buckets for a single account"""
        assets = []
        
        try:
            # Use master session for master account, assume role for others
            if account_id == self.master_account_id:
                session = self.master_session
            else:
                session = self.assume_role_session(account_id, 'us-east-1')  # S3 is global
                if not session:
                    return assets
            
            print(f"    Scanning S3 buckets for account {account_id}")
            assets.extend(self.get_s3_buckets(session, account_id))
            
        except Exception as e:
            print(f"Error scanning S3 for account {account_id}: {e}")
        
        return assets
    
    def inventory_all_assets(self, max_workers=10):
        """
        Inventory all assets across all organization accounts and regions
        
        Args:
            max_workers (int): Maximum number of concurrent threads
        """
        accounts = self.get_organization_accounts()
        all_assets = []
        
        # Create list of all account-region combinations
        scan_jobs = []
        for account in accounts:
            account_id = account['Id']
            for region in self.regions:
                scan_jobs.append((account_id, region))
        
        print(f"\nStarting parallel scan of {len(scan_jobs)} account-region combinations...")
        
        # Scan all account-region combinations in parallel
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            future_to_job = {
                executor.submit(self.scan_account_region, account_id, region): (account_id, region)
                for account_id, region in scan_jobs
            }
            
            for future in as_completed(future_to_job):
                account_id, region = future_to_job[future]
                try:
                    assets = future.result()
                    all_assets.extend(assets)
                except Exception as e:
                    print(f"Error in scan job for {account_id}-{region}: {e}")
        
        # Scan S3 buckets for each account (S3 is global)
        # print(f"\nScanning S3 buckets for {len(accounts)} accounts...")
        # with ThreadPoolExecutor(max_workers=max_workers) as executor:
        #     future_to_account = {
        #         executor.submit(self.scan_account_s3, account['Id']): account['Id']
        #         for account in accounts
        #     }
            
        #     for future in as_completed(future_to_account):
        #         account_id = future_to_account[future]
        #         try:
        #             assets = future.result()
        #             all_assets.extend(assets)
        #         except Exception as e:
        #             print(f"Error in S3 scan for {account_id}: {e}")
        
        return all_assets
    
    def export_to_csv(self, assets, filename=None):
        """
        Export assets to CSV file with custom format
        
        Args:
            assets (list): List of asset dictionaries
            filename (str): Output filename. If None, generates timestamp-based name.
        """
        if not filename:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"aws_organization_asset_inventory_{timestamp}.csv"
        
        if not assets:
            print("No assets found to export.")
            return
        
        # Define CSV headers as per requirements
        fieldnames = [
            'Asset Type',
            'IT Department', 
            'Asset ID/ARN',
            'Asset Name/Hostname',
            'IP Address',
            'MAC Address',
            'Operating System Version',
            'Technical Owner',
            'Account ID',
            'Region'
        ]
        
        try:
            with open(filename, 'w', newline='', encoding='utf-8') as csvfile:
                writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
                writer.writeheader()
                writer.writerows(assets)
            
            print(f"\nOrganization asset inventory exported to: {filename}")
            print(f"Total assets found: {len(assets)}")
            
            # Print summary by asset type
            asset_counts = {}
            for asset in assets:
                asset_type = asset['Asset Type']
                asset_counts[asset_type] = asset_counts.get(asset_type, 0) + 1
            
            print("\nAsset Summary:")
            for asset_type, count in sorted(asset_counts.items()):
                print(f"  {asset_type}: {count}")
            
            # Print account summary
            account_counts = {}
            for asset in assets:
                account_id = asset.get('Account ID', 'Unknown')
                account_counts[account_id] = account_counts.get(account_id, 0) + 1
            
            print("\nAccount Summary:")
            for account_id, count in sorted(account_counts.items()):
                print(f"  {account_id}: {count}")
            
            # Print region summary
            region_counts = {}
            for asset in assets:
                region = asset.get('Region', 'Unknown')
                region_counts[region] = region_counts.get(region, 0) + 1
            
            print("\nRegion Summary:")
            for region, count in sorted(region_counts.items()):
                print(f"  {region}: {count}")
                
        except Exception as e:
            print(f"Error writing CSV file: {e}")

def main():
    """Main function to run the organization-wide asset inventory"""
    
    # Configuration
    AWS_PROFILE = None  # Set to your AWS profile name, or None for default
    OUTPUT_FILE = None  # Set to desired filename, or None for auto-generated
    EXECUTION_ROLE_NAME = 'AWSControlTowerExecution'  # Role to assume in member accounts
    MAX_WORKERS = 20  # Number of concurrent threads (adjust based on your needs)
    
    print("AWS Organization Asset Inventory")
    print("=" * 50)
    print(f"Execution Role: {EXECUTION_ROLE_NAME}")
    print(f"Max Concurrent Workers: {MAX_WORKERS}")
    
    try:
        # Initialize the inventory tool
        inventory = AWSOrganizationAssetInventory(
            profile_name=AWS_PROFILE,
            execution_role_name=EXECUTION_ROLE_NAME
        )
        
        # Scan for assets across all accounts and regions
        print("Starting organization-wide asset discovery...")
        start_time = time.time()
        
        assets = inventory.inventory_all_assets(max_workers=MAX_WORKERS)
        
        end_time = time.time()
        print(f"Asset discovery completed in {end_time - start_time:.2f} seconds")
        
        # Export to CSV
        inventory.export_to_csv(assets, filename=OUTPUT_FILE)
        
    except KeyboardInterrupt:
        print("\nInventory cancelled by user.")
    except Exception as e:
        print(f"Error during inventory: {e}")

if __name__ == "__main__":
    main()