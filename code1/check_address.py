import pandas as pd
import json
import os

def check_address():
    excel_path = r'D:\yh_soft\yh_jiazheng_h5\需求\2023-03-17最新行政区划.xlsx'
    json_path = r'D:\yh_soft\yh_jiazheng_h5\code\address.json'
    
    print(f"Loading Excel: {excel_path}")
    try:
        # Try to read the excel file. We assume columns are Province, City, District
        df = pd.read_excel(excel_path)
    except Exception as e:
        print(f"Error reading excel: {e}")
        return

    print("Excel loaded. Columns:", df.columns.tolist())
    
    # Assuming columns are the first three: Province, City, District
    # We will normalize column names if they are different
    prov_col = df.columns[0]
    city_col = df.columns[1]
    dist_col = df.columns[2]
    
    print(f"Using columns: {prov_col}, {city_col}, {dist_col}")

    with open(json_path, 'r', encoding='utf-8') as f:
        address_data = json.load(f)

    missing_provinces = []
    missing_cities = []
    missing_districts = []

    # Get all unique provinces from Excel
    excel_provinces = df[prov_col].unique()
    
    for prov in excel_provinces:
        prov = str(prov).strip()
        if prov not in address_data:
            missing_provinces.append(prov)
            continue
        
        # Get all cities for this province in Excel
        prov_df = df[df[prov_col] == prov]
        excel_cities = prov_df[city_col].unique()
        
        for city in excel_cities:
            city = str(city).strip()
            if city not in address_data[prov]:
                missing_cities.append(f"{prov} -> {city}")
                continue
            
            # Get all districts for this city in Excel
            city_df = prov_df[prov_df[city_col] == city]
            excel_districts = set(city_df[dist_col].dropna().astype(str).str.strip().tolist())
            
            json_districts = set(address_data[prov][city])
            
            # Districts in Excel but not in JSON
            diff = excel_districts - json_districts
            if diff:
                missing_districts.append(f"{prov} -> {city} missing: {list(diff)}")

    print("\n--- CHECK RESULT ---")
    print(f"Missing Provinces: {len(missing_provinces)}")
    for p in missing_provinces: print(p)
    
    print(f"\nMissing Cities: {len(missing_cities)}")
    for c in missing_cities: print(c)
    
    print(f"\nMissing Districts: {len(missing_districts)}")
    for d in missing_districts[:50]: print(d) # limit output
    if len(missing_districts) > 50:
        print(f"... and {len(missing_districts)-50} more")

if __name__ == "__main__":
    check_address()
