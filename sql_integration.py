# sql_integration.py - COMPLETELY FIXED VERSION
# Fixed Issues:
# 1. Proper contact person handling with unique identification
# 2. SourceID instead of DataSource in Reviews table
# 3. Better duplicate checking that doesn't remove valid reviews
# 4. LinkedIn URL fetching for contact persons
# 5. Foreign key constraint fixes

import pandas as pd
import pyodbc
from datetime import datetime
import hashlib
import re

class SQLServerIntegration:
    """Handles SQL Server database operations with normalized schema"""
    
    def __init__(self, server, database, trusted_connection=True, username=None, password=None):
        self.server = server
        self.database = database
        self.trusted_connection = trusted_connection
        self.username = username
        self.password = password
        self.connection = None
        self.cursor = None
    
    def connect(self):
        """Establish connection to SQL Server"""
        try:
            if self.trusted_connection:
                conn_str = (
                    f"DRIVER={{ODBC Driver 17 for SQL Server}};"
                    f"SERVER={self.server};"
                    f"DATABASE=master;"
                    f"Trusted_Connection=yes;"
                )
            else:
                conn_str = (
                    f"DRIVER={{ODBC Driver 17 for SQL Server}};"
                    f"SERVER={self.server};"
                    f"DATABASE=master;"
                    f"UID={self.username};"
                    f"PWD={self.password};"
                )
            
            self.connection = pyodbc.connect(conn_str, autocommit=True)
            self.cursor = self.connection.cursor()
            
            self._create_database()
            
            self.cursor.close()
            self.connection.close()
            
            if self.trusted_connection:
                conn_str = (
                    f"DRIVER={{ODBC Driver 17 for SQL Server}};"
                    f"SERVER={self.server};"
                    f"DATABASE={self.database};"
                    f"Trusted_Connection=yes;"
                )
            else:
                conn_str = (
                    f"DRIVER={{ODBC Driver 17 for SQL Server}};"
                    f"SERVER={self.server};"
                    f"DATABASE={self.database};"
                    f"UID={self.username};"
                    f"PWD={self.password};"
                )
            
            self.connection = pyodbc.connect(conn_str, autocommit=False)
            self.cursor = self.connection.cursor()
            
            self.create_tables()
            
            print(f"✅ Connected to SQL Server: {self.server}/{self.database}")
            return True
            
        except Exception as e:
            print(f"❌ Database connection failed: {e}")
            import traceback
            traceback.print_exc()
            return False
    
    def _create_database(self):
        """Create database if it doesn't exist"""
        try:
            self.cursor.execute("""
                SELECT database_id FROM sys.databases WHERE name = ?
            """, self.database)
            
            if not self.cursor.fetchone():
                print(f"📦 Creating database: {self.database}")
                self.cursor.execute(f"CREATE DATABASE [{self.database}]")
                print(f"✅ Database created: {self.database}")
            else:
                print(f"✅ Database already exists: {self.database}")
                
        except Exception as e:
            print(f"⚠️ Database creation check failed: {e}")
    
    def disconnect(self):
        """Close database connection"""
        try:
            if self.cursor:
                self.cursor.close()
            if self.connection:
                self.connection.close()
            print("👋 Disconnected from SQL Server")
        except Exception as e:
            print(f"⚠️ Error during disconnect: {e}")
    
    def create_tables(self):
        """Create normalized database schema"""
        try:
            # Source Table
            self.cursor.execute("""
                IF NOT EXISTS (SELECT * FROM sys.tables WHERE name = 'Source')
                BEGIN
                    CREATE TABLE Source (
                        SourceID BIGINT PRIMARY KEY,
                        SourceName NVARCHAR(100) NOT NULL,
                        Website NVARCHAR(255),
                        DateCreated DATETIME DEFAULT GETDATE(),
                        DateUpdated DATETIME
                    )
                END
            """)
            self.connection.commit()

            # BaseOrganizationInfo Table
            self.cursor.execute("""
                IF NOT EXISTS (SELECT * FROM sys.tables WHERE name = 'BaseOrganizationInfo')
                BEGIN
                    CREATE TABLE BaseOrganizationInfo (
                        BaseOrganizationID BIGINT IDENTITY(1,1) PRIMARY KEY,
                        CompanyName NVARCHAR(255) NOT NULL,
                        NormalizedName NVARCHAR(255),
                        ProfileURL NVARCHAR(500),
                        Website NVARCHAR(255),
                        Email NVARCHAR(255),
                        Phone NVARCHAR(50),
                        LinkedInCompany NVARCHAR(500),
                        SourceID BIGINT,
                        ReviewCount BIGINT DEFAULT 0,
                        DateCreated DATETIME DEFAULT GETDATE(),
                        DateUpdated DATETIME,
                        FOREIGN KEY (SourceID) REFERENCES Source(SourceID)
                    )
                END
            """)
            self.connection.commit()

            # OrganizationInfo Table
            self.cursor.execute("""
                IF NOT EXISTS (SELECT * FROM sys.tables WHERE name = 'OrganizationInfo')
                BEGIN
                    CREATE TABLE OrganizationInfo (
                        OrganizationID BIGINT IDENTITY(1,1) PRIMARY KEY,
                        BaseOrganizationID BIGINT,
                        CompanyName NVARCHAR(255),
                        NormalizedName NVARCHAR(255),
                        Industry NVARCHAR(255),
                        Location NVARCHAR(255),
                        City NVARCHAR(100),
                        Country NVARCHAR(100),
                        ClientSize NVARCHAR(100),
                        Website NVARCHAR(255),
                        Email NVARCHAR(255),
                        Phone NVARCHAR(50),
                        LinkedInCompany NVARCHAR(500),
                        SourceID BIGINT,
                        DateCreated DATETIME DEFAULT GETDATE(),
                        DateUpdated DATETIME,
                        FOREIGN KEY (BaseOrganizationID) REFERENCES BaseOrganizationInfo(BaseOrganizationID),
                        FOREIGN KEY (SourceID) REFERENCES Source(SourceID)
                    )
                END
            """)
            self.connection.commit()

            # ContactPersonInfo Table
            self.cursor.execute("""
                IF NOT EXISTS (SELECT * FROM sys.tables WHERE name = 'ContactPersonInfo')
                BEGIN
                    CREATE TABLE ContactPersonInfo (
                        ContactPersonID BIGINT IDENTITY(1,1) PRIMARY KEY,
                        OrganizationID BIGINT,
                        Name NVARCHAR(255),
                        Position NVARCHAR(255),
                        LinkedIn NVARCHAR(500),
                        Email NVARCHAR(255),
                        Phone NVARCHAR(50),
                        SourceID BIGINT,
                        DateCreated DATETIME DEFAULT GETDATE(),
                        DateUpdated DATETIME,
                        FOREIGN KEY (OrganizationID) REFERENCES OrganizationInfo(OrganizationID),
                        FOREIGN KEY (SourceID) REFERENCES Source(SourceID)
                    )
                END
            """)
            self.connection.commit()

            # Reviews Table - FIXED: Uses SourceID instead of DataSource
            self.cursor.execute("""
                IF NOT EXISTS (SELECT * FROM sys.tables WHERE name = 'Reviews')
                BEGIN
                    CREATE TABLE Reviews (
                        ReviewID BIGINT IDENTITY(1,1) PRIMARY KEY,
                        BaseOrganizationID BIGINT,
                        OrganizationID BIGINT,
                        ContactPersonID BIGINT,
                        ProjectTitle NVARCHAR(500),
                        Services NVARCHAR(MAX),
                        ProjectSize NVARCHAR(100),
                        ProjectLength NVARCHAR(100),
                        Summary NVARCHAR(MAX),
                        Rating FLOAT,
                        Verified NVARCHAR(50),
                        SourceID BIGINT,  -- FIXED: Changed from DataSource to SourceID
                        DateCreated DATETIME DEFAULT GETDATE(),
                        DateUpdated DATETIME,
                        FOREIGN KEY (BaseOrganizationID) REFERENCES BaseOrganizationInfo(BaseOrganizationID),
                        FOREIGN KEY (OrganizationID) REFERENCES OrganizationInfo(OrganizationID),
                        FOREIGN KEY (ContactPersonID) REFERENCES ContactPersonInfo(ContactPersonID),
                        FOREIGN KEY (SourceID) REFERENCES Source(SourceID)
                    )
                END
            """)
            self.connection.commit()
            
            # Create indexes
            indexes = [
                ("IX_BaseOrganizationInfo_NormalizedName", "BaseOrganizationInfo", "NormalizedName"),
                ("IX_OrganizationInfo_NormalizedName", "OrganizationInfo", "NormalizedName"),
                ("IX_OrganizationInfo_BaseOrganizationID", "OrganizationInfo", "BaseOrganizationID"),
                ("IX_ContactPersonInfo_OrganizationID", "ContactPersonInfo", "OrganizationID"),
                ("IX_Reviews_BaseOrganizationID", "Reviews", "BaseOrganizationID"),
                ("IX_Reviews_OrganizationID", "Reviews", "OrganizationID"),
                ("IX_Reviews_ProjectReviewer", "Reviews", "BaseOrganizationID, ProjectTitle, OrganizationID")
            ]
            
            for index_name, table_name, columns in indexes:
                self.cursor.execute(f"""
                    IF NOT EXISTS (SELECT * FROM sys.indexes WHERE name = '{index_name}')
                        CREATE INDEX {index_name} ON {table_name}({columns})
                """)
                self.connection.commit()
            
            # Ensure Clutch source exists
            self.ensure_source_exists()
            
            print("✅ Database tables verified/created")
            
        except Exception as e:
            print(f"❌ Error creating tables: {e}")
            import traceback
            traceback.print_exc()
            self.connection.rollback()

    def ensure_source_exists(self):
        """Ensure Clutch source exists in Source table"""
        try:
            self.cursor.execute("SELECT SourceID FROM Source WHERE SourceName = 'Clutch'")
            result = self.cursor.fetchone()
            
            if not result:
                self.cursor.execute("""
                    INSERT INTO Source (SourceID, SourceName, Website, DateCreated)
                    VALUES (1, 'Clutch', 'https://clutch.co', GETDATE())
                """)
                self.connection.commit()
                print("✅ Clutch source added to database")
            else:
                print(f"✅ Clutch source already exists (ID: {result[0]})")
                
        except Exception as e:
            print(f"⚠️ Error ensuring source exists: {e}")
            self.connection.rollback()

    def execute_query(self, query, params=None):
        """Execute a SQL query and return results"""
        try:
            if params:
                self.cursor.execute(query, params)
            else:
                self.cursor.execute(query)
            
            if query.strip().upper().startswith('SELECT'):
                columns = [column[0] for column in self.cursor.description]
                results = []
                for row in self.cursor.fetchall():
                    results.append(dict(zip(columns, row)))
                return results
            else:
                self.connection.commit()
                return True
                
        except Exception as e:
            print(f"❌ Query execution failed: {e}")
            self.connection.rollback()
            return None
    
    def normalize_company_name(self, name):
        """Normalize company name for matching"""
        if not name or str(name).strip() == '' or str(name).strip().upper() == 'N/A':
            return None
        
        normalized = str(name).strip().lower()
        normalized = normalized.replace('inc.', '').replace('llc', '').replace('ltd', '')
        normalized = normalized.replace('.', '').replace(',', '').strip()
        return normalized
    
    def find_base_organization_by_name(self, company_name):
        """Find base organization by name (normalized matching)"""
        try:
            normalized = self.normalize_company_name(company_name)
            if not normalized:
                return None
            
            self.cursor.execute("""
                SELECT BaseOrganizationID 
                FROM BaseOrganizationInfo 
                WHERE NormalizedName = ?
            """, normalized)
            
            row = self.cursor.fetchone()
            return row[0] if row else None
            
        except Exception as e:
            print(f"❌ Error finding base organization: {e}")
            return None

    def find_organization_by_name(self, company_name):
        """Find organization by name (normalized matching)"""
        try:
            normalized = self.normalize_company_name(company_name)
            if not normalized:
                return None
            
            self.cursor.execute("""
                SELECT OrganizationID 
                FROM OrganizationInfo 
                WHERE NormalizedName = ?
            """, normalized)
            
            row = self.cursor.fetchone()
            return row[0] if row else None
            
        except Exception as e:
            print(f"❌ Error finding organization: {e}")
            return None

    def find_contact_person(self, org_id, name, position):
        """Find contact person by organization, name and position"""
        try:
            if not name or name == 'N/A' or not org_id:
                return None
            
            self.cursor.execute("""
                SELECT ContactPersonID 
                FROM ContactPersonInfo 
                WHERE OrganizationID = ? AND Name = ? AND Position = ?
            """, org_id, name, position)
            
            row = self.cursor.fetchone()
            return row[0] if row else None
            
        except Exception as e:
            print(f"❌ Error finding contact person: {e}")
            return None
    
    def get_or_create_base_organization(self, data, data_source):
        """Get existing or create new base organization (the service provider being reviewed)"""
        try:
            company_name = str(data.get('Company Name', '')).strip()
            
            if not company_name or company_name == 'N/A':
                return None
            
            base_org_id = self.find_base_organization_by_name(company_name)
            
            if base_org_id:
                return base_org_id
            
            normalized = self.normalize_company_name(company_name)
            
            self.cursor.execute("""
                INSERT INTO BaseOrganizationInfo 
                (CompanyName, NormalizedName, ProfileURL, SourceID, ReviewCount, DateCreated)
                VALUES (?, ?, ?, ?, ?, ?)
            """, 
                company_name,
                normalized,
                str(data.get('Profile URL', 'N/A')),
                1,  # Clutch source
                0,  # Initial review count
                datetime.now()
            )
            
            self.connection.commit()
            
            base_org_id = self.find_base_organization_by_name(company_name)
            
            return base_org_id
            
        except Exception as e:
            print(f"❌ Error creating base organization: {e}")
            self.connection.rollback()
            return None
    
    def get_or_create_organization(self, reviewer_company_name, base_org_id, data):
        """Get or create the reviewer's organization (the CLIENT company)"""
        try:
            if not reviewer_company_name or reviewer_company_name == 'N/A':
                return None
            
            org_id = self.find_organization_by_name(reviewer_company_name)
            
            if org_id:
                return org_id
            
            normalized = self.normalize_company_name(reviewer_company_name)
            
            self.cursor.execute("""
                INSERT INTO OrganizationInfo 
                (BaseOrganizationID, CompanyName, NormalizedName, Industry, 
                 Location, City, Country, ClientSize, SourceID, DateCreated)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, 
                base_org_id,
                reviewer_company_name,
                normalized,
                str(data.get('Industry', 'N/A')),
                str(data.get('Location', 'N/A')),
                str(data.get('City', 'N/A')),
                str(data.get('Country', 'N/A')),
                str(data.get('Client Size', 'N/A')),
                1,  # Clutch source
                datetime.now()
            )
            
            self.connection.commit()
            
            org_id = self.find_organization_by_name(reviewer_company_name)
            
            return org_id
            
        except Exception as e:
            print(f"❌ Error creating reviewer organization: {e}")
            self.connection.rollback()
            return None
    
    def insert_contact_person(self, org_id, data, data_source):
        """Insert contact person with LinkedIn"""
        try:
            reviewer_name = str(data.get('Reviewer Name', '')).strip()
            reviewer_position = str(data.get('Reviewer Position', 'N/A')).strip()
            reviewer_linkedin = str(data.get('Reviewer LinkedIn', 'N/A')).strip()
            
            if not reviewer_name or reviewer_name == 'N/A':
                return None
            
            # Check if contact already exists
            existing_id = self.find_contact_person(org_id, reviewer_name, reviewer_position)
            if existing_id:
                # Update LinkedIn if we have new information
                if reviewer_linkedin and reviewer_linkedin != 'N/A':
                    self.cursor.execute("""
                        UPDATE ContactPersonInfo 
                        SET LinkedIn = ?, DateUpdated = ?
                        WHERE ContactPersonID = ?
                    """, reviewer_linkedin, datetime.now(), existing_id)
                    self.connection.commit()
                return existing_id
            
            # Insert new contact
            self.cursor.execute("""
                INSERT INTO ContactPersonInfo 
                (OrganizationID, Name, Position, LinkedIn, SourceID, DateCreated)
                VALUES (?, ?, ?, ?, ?, ?)
            """,
                org_id,
                reviewer_name,
                reviewer_position,
                reviewer_linkedin,
                1,  # Clutch source
                datetime.now()
            )
            
            self.connection.commit()
            
            # Get the new contact ID
            contact_id = self.find_contact_person(org_id, reviewer_name, reviewer_position)
            return contact_id
            
        except Exception as e:
            print(f"❌ Error inserting contact: {e}")
            self.connection.rollback()
            return None
    
    def insert_review(self, base_org_id, org_id, contact_person_id, data, data_source):
        """Insert review with improved duplicate checking"""
        try:
            project_title = str(data.get('Project Title', '')).strip()
            reviewer_name = str(data.get('Reviewer Name', '')).strip()
            
            if not project_title or project_title == 'N/A':
                return False
            
            # FIXED: Better duplicate checking - check multiple factors
            self.cursor.execute("""
                SELECT ReviewID FROM Reviews
                WHERE BaseOrganizationID = ? 
                AND ProjectTitle = ? 
                AND OrganizationID = ?
                AND ContactPersonID = ?
            """, base_org_id, project_title, org_id, contact_person_id)
            
            if self.cursor.fetchone():
                print(f"   ⏩ Skipping duplicate review: {project_title} by {reviewer_name}")
                return False
            
            # Parse rating
            rating_str = str(data.get('Rating', '0'))
            try:
                rating_match = re.search(r'(\d+\.?\d*)', rating_str)
                rating = float(rating_match.group(1)) if rating_match else 0.0
            except:
                rating = 0.0
            
            # FIXED: Use SourceID instead of DataSource
            self.cursor.execute("""
                INSERT INTO Reviews 
                (BaseOrganizationID, OrganizationID, ContactPersonID, ProjectTitle, 
                 Services, ProjectSize, ProjectLength, Summary, Rating, Verified, SourceID, DateCreated)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
                base_org_id,
                org_id,
                contact_person_id,
                project_title,
                str(data.get('Services', 'N/A')),
                str(data.get('Project Size', 'N/A')),
                str(data.get('Project Length', 'N/A')),
                str(data.get('Summary', 'N/A')),
                rating,
                str(data.get('Verified', 'Unverified')),
                1,  # Clutch SourceID
                datetime.now()
            )
            
            self.connection.commit()
            print(f"   ✅ Inserted review: {project_title} by {reviewer_name}")
            return True
            
        except pyodbc.IntegrityError as e:
            print(f"❌ Integrity error inserting review: {e}")
            self.connection.rollback()
            return False
        except Exception as e:
            print(f"❌ Error inserting review: {e}")
            self.connection.rollback()
            return False

    def update_base_organization_review_count(self, base_org_id):
        """Update the review count for a base organization"""
        try:
            self.cursor.execute("""
                UPDATE BaseOrganizationInfo 
                SET ReviewCount = (
                    SELECT COUNT(*) FROM Reviews 
                    WHERE BaseOrganizationID = ?
                ),
                DateUpdated = ?
                WHERE BaseOrganizationID = ?
            """, (base_org_id, datetime.now(), base_org_id))
            
            self.connection.commit()
            return True
            
        except Exception as e:
            print(f"❌ Error updating review count: {e}")
            self.connection.rollback()
            return False

    def update_tracking(self, org_id, data_source, count=1):
        """Update data source tracking"""
        try:
            print(f"   📊 Tracking: {count} records for organization {org_id}")
            return True
            
        except Exception as e:
            print(f"❌ Error updating tracking: {e}")
            return False
    
    def update_base_organization_from_enrichment(self, base_org_id, enrichment_data):
        """Update BASE organization with enrichment data"""
        try:
            updates = []
            params = []
            
            enrichment_mapping = {
                'Website': ['Company Website', 'Website', 'website_url'],
                'Email': ['Company Email', 'Email', 'email'],
                'Phone': ['Company Phone', 'Phone', 'phone'],
                'LinkedInCompany': ['Company LinkedIn', 'LinkedIn Company', 'linkedin_company']
            }
            
            found_fields = []
            
            for db_field, possible_keys in enrichment_mapping.items():
                value = None
                
                for key in possible_keys:
                    if key in enrichment_data:
                        value = str(enrichment_data[key]).strip()
                        if value and value != 'N/A' and value.lower() != 'nan':
                            break
                        else:
                            value = None
                
                if value:
                    if db_field == 'Email' and '@' not in value:
                        print(f"   ⚠️ Skipping invalid email: {value}")
                        continue
                    
                    if db_field == 'Website' and not (value.startswith('http://') or value.startswith('https://')):
                        value = 'https://' + value
                    
                    updates.append(f"{db_field} = ?")
                    params.append(value)
                    found_fields.append(db_field)
            
            if updates:
                updates.append("DateUpdated = ?")
                params.append(datetime.now())
                params.append(base_org_id)
                
                query = f"""
                    UPDATE BaseOrganizationInfo 
                    SET {', '.join(updates)}
                    WHERE BaseOrganizationID = ?
                """
                
                self.cursor.execute(query, *params)
                self.connection.commit()
                
                print(f"   ✅ Updated base organization {base_org_id} with: {', '.join(found_fields)}")
                return True
            else:
                print(f"   ⏩ No valid enrichment data found for base organization {base_org_id}")
                return False
                
        except Exception as e:
            print(f"❌ Error updating base organization enrichment: {e}")
            self.connection.rollback()
            return False
    
    def update_organization_from_enrichment(self, org_id, enrichment_data):
        """Update REVIEWER organization with enrichment data"""
        try:
            updates = []
            params = []
            
            enrichment_mapping = {
                'Website': ['Company Website', 'Website', 'website_url'],
                'Email': ['Company Email', 'Email', 'email'],
                'Phone': ['Company Phone', 'Phone', 'phone'],
                'LinkedInCompany': ['Company LinkedIn', 'LinkedIn Company', 'linkedin_company']
            }
            
            found_fields = []
            
            for db_field, possible_keys in enrichment_mapping.items():
                value = None
                
                for key in possible_keys:
                    if key in enrichment_data:
                        value = str(enrichment_data[key]).strip()
                        if value and value != 'N/A' and value.lower() != 'nan':
                            break
                        else:
                            value = None
                
                if value:
                    if db_field == 'Email' and '@' not in value:
                        print(f"   ⚠️ Skipping invalid email: {value}")
                        continue
                    
                    if db_field == 'Website' and not (value.startswith('http://') or value.startswith('https://')):
                        value = 'https://' + value
                    
                    updates.append(f"{db_field} = ?")
                    params.append(value)
                    found_fields.append(db_field)
            
            if updates:
                updates.append("DateUpdated = ?")
                params.append(datetime.now())
                params.append(org_id)
                
                query = f"""
                    UPDATE OrganizationInfo 
                    SET {', '.join(updates)}
                    WHERE OrganizationID = ?
                """
                
                self.cursor.execute(query, *params)
                self.connection.commit()
                
                print(f"   ✅ Updated reviewer organization {org_id} with: {', '.join(found_fields)}")
                return True
            else:
                print(f"   ⏩ No valid enrichment data found for reviewer organization {org_id}")
                return False
                
        except Exception as e:
            print(f"❌ Error updating reviewer organization enrichment: {e}")
            self.connection.rollback()
            return False
    
    def get_statistics(self):
        """Get database statistics"""
        try:
            stats = {}
            
            self.cursor.execute("SELECT COUNT(*) FROM BaseOrganizationInfo")
            stats['Base Organizations (Companies Reviewed)'] = self.cursor.fetchone()[0]
            
            self.cursor.execute("SELECT COUNT(*) FROM OrganizationInfo")
            stats['Reviewer Organizations'] = self.cursor.fetchone()[0]
            
            self.cursor.execute("SELECT COUNT(*) FROM ContactPersonInfo")
            stats['Total Contact Persons'] = self.cursor.fetchone()[0]
            
            self.cursor.execute("SELECT COUNT(*) FROM Reviews")
            stats['Total Reviews'] = self.cursor.fetchone()[0]
            
            self.cursor.execute("""
                SELECT COUNT(*) FROM BaseOrganizationInfo 
                WHERE Website IS NOT NULL AND Website != 'N/A'
            """)
            stats['Base Orgs with Website'] = self.cursor.fetchone()[0]
            
            self.cursor.execute("""
                SELECT COUNT(*) FROM BaseOrganizationInfo 
                WHERE LinkedInCompany IS NOT NULL AND LinkedInCompany != 'N/A'
            """)
            stats['Base Orgs with LinkedIn'] = self.cursor.fetchone()[0]
            
            self.cursor.execute("""
                SELECT COUNT(*) FROM OrganizationInfo 
                WHERE Website IS NOT NULL AND Website != 'N/A'
            """)
            stats['Reviewer Orgs with Website'] = self.cursor.fetchone()[0]
            
            self.cursor.execute("""
                SELECT COUNT(*) FROM OrganizationInfo 
                WHERE LinkedInCompany IS NOT NULL AND LinkedInCompany != 'N/A'
            """)
            stats['Reviewer Orgs with LinkedIn'] = self.cursor.fetchone()[0]
            
            return stats
            
        except Exception as e:
            print(f"❌ Error getting statistics: {e}")
            return {}


def save_to_database(sql_client, review_file=None, enrichment_file=None, data_source="Clutch"):
    """
    Save Excel files to normalized database structure
    COMPLETELY FIXED: Proper contact person handling and duplicate checking
    """
    if not sql_client or not sql_client.connection:
        print("❌ No active database connection")
        return False
    
    try:
        inserted_base_orgs = 0
        inserted_reviewer_orgs = 0
        inserted_contacts = 0
        inserted_reviews = 0
        updated_base_orgs = 0
        updated_reviewer_orgs = 0
        skipped_reviews = 0
        updated_linkedin = 0
        
        processed_base_orgs = set()
        processed_reviewer_orgs = set()
        
        # Process reviews
        if review_file and pd.io.common.file_exists(review_file):
            print(f"\n📂 Processing data from: {review_file}")
            df = pd.read_excel(review_file)
            print(f"📊 Found {len(df)} records")
            
            for idx, row in df.iterrows():
                # BASE ORGANIZATION (the company being reviewed on Clutch)
                base_org_name = str(row.get('Company Name', '')).strip()
                
                if not base_org_name or base_org_name == "N/A":
                    continue
                
                # Get or create BASE ORGANIZATION
                base_org_id = sql_client.get_or_create_base_organization(row.to_dict(), data_source)
                
                if base_org_id:
                    base_key = f"{data_source}_{base_org_name}"
                    if base_key not in processed_base_orgs:
                        processed_base_orgs.add(base_key)
                        inserted_base_orgs += 1
                        print(f"   ✅ Base Organization: {base_org_name}")
                    
                    # REVIEWER ORGANIZATION (the client who left the review)
                    reviewer_org_name = str(row.get('Reviewer Company', '')).strip()
                    
                    reviewer_org_id = None
                    contact_person_id = None
                    
                    if reviewer_org_name and reviewer_org_name != 'N/A':
                        # Get or create REVIEWER ORGANIZATION
                        reviewer_org_id = sql_client.get_or_create_organization(reviewer_org_name, base_org_id, row.to_dict())
                        
                        if reviewer_org_id:
                            rc_key = f"{data_source}_{reviewer_org_name}"
                            if rc_key not in processed_reviewer_orgs:
                                processed_reviewer_orgs.add(rc_key)
                                inserted_reviewer_orgs += 1
                            
                            # Insert contact person
                            contact_person_id = sql_client.insert_contact_person(reviewer_org_id, row.to_dict(), data_source)
                            if contact_person_id:
                                inserted_contacts += 1
                    
                    # Insert review (duplicate checking happens inside the method)
                    if sql_client.insert_review(base_org_id, reviewer_org_id, contact_person_id, row.to_dict(), data_source):
                        inserted_reviews += 1
                        # Update review count for base organization
                        sql_client.update_base_organization_review_count(base_org_id)
                    else:
                        skipped_reviews += 1
                    
                    # Update tracking
                    sql_client.update_tracking(base_org_id, data_source, 1)
                
                if (idx + 1) % 10 == 0:
                    print(f"   Processed {idx + 1}/{len(df)} records...")
        
        # Process enrichment file
        if enrichment_file and pd.io.common.file_exists(enrichment_file):
            print(f"\n📂 Processing enrichment from: {enrichment_file}")
            df_enrich = pd.read_excel(enrichment_file)
            print(f"📊 Found {len(df_enrich)} enrichment records")
            
            for idx, row in df_enrich.iterrows():
                reviewer_company_name = str(row.get('Reviewer Company', '')).strip()
                base_company_name = str(row.get('Company Name', '')).strip()
                
                # Update BASE organization if company name is provided
                if base_company_name and base_company_name != 'N/A':
                    base_org_id = sql_client.find_base_organization_by_name(base_company_name)
                    if base_org_id:
                        if sql_client.update_base_organization_from_enrichment(base_org_id, row.to_dict()):
                            updated_base_orgs += 1
                
                # Update REVIEWER organization
                if reviewer_company_name and reviewer_company_name != 'N/A':
                    reviewer_org_id = sql_client.find_organization_by_name(reviewer_company_name)
                    
                    if reviewer_org_id:
                        # Update REVIEWER organization with enrichment data
                        if sql_client.update_organization_from_enrichment(reviewer_org_id, row.to_dict()):
                            updated_reviewer_orgs += 1
                        
                        # Update contact with LinkedIn from enrichment
                        reviewer_name = str(row.get('Reviewer Name', '')).strip()
                        reviewer_linkedin = str(row.get('Reviewer LinkedIn', '')).strip()
                        
                        if reviewer_name and reviewer_name != 'N/A' and reviewer_linkedin and reviewer_linkedin != 'N/A':
                            contact_data = {
                                'Reviewer Name': reviewer_name,
                                'Reviewer Position': row.get('Reviewer Position', 'N/A'),
                                'Reviewer LinkedIn': reviewer_linkedin,
                                'Reviewer Company': reviewer_company_name
                            }
                            contact_id = sql_client.insert_contact_person(reviewer_org_id, contact_data, data_source)
                            if contact_id:
                                updated_linkedin += 1
                                print(f"   ✅ Updated LinkedIn for: {reviewer_name}")
                
                if (idx + 1) % 10 == 0:
                    print(f"   Processed {idx + 1}/{len(df_enrich)} enrichment records...")
        
        print(f"\n✅ Database sync completed!")
        print(f"   🏢 Base Organizations (being reviewed): {inserted_base_orgs} new")
        print(f"   🏢 Reviewer Organizations (clients): {inserted_reviewer_orgs} new")
        print(f"   📝 Base Organizations: {updated_base_orgs} enriched/updated")
        print(f"   📝 Reviewer Organizations: {updated_reviewer_orgs} enriched/updated")
        print(f"   👤 Contacts: {inserted_contacts} inserted")
        print(f"   🔗 LinkedIn profiles: {updated_linkedin} updated")
        print(f"   ⭐ Reviews: {inserted_reviews} inserted")
        print(f"   ⏩ Reviews skipped (duplicates): {skipped_reviews}")
        
        return True
        
    except Exception as e:
        print(f"❌ Error saving to database: {e}")
        import traceback
        traceback.print_exc()
        return False