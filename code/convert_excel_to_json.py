import pandas as pd
import json
import os

def convert():
    excel_path = r'D:\yh_soft\yh_jiazheng_h5\需求\2023-03-17最新行政区划.xlsx'
    json_path = r'D:\yh_soft\yh_jiazheng_h5\code\address.json'
    
    print(f"Reading Excel: {excel_path}")
    try:
        # Read excel. We'll use the first 3 columns as Province, City, District
        df = pd.read_excel(excel_path)
    except Exception as e:
        print(f"Error reading excel: {e}")
        return

    # Filter out rows with NaN in critical columns
    df = df.dropna(subset=[df.columns[0], df.columns[1], df.columns[2]])
    
    prov_col = df.columns[0]
    city_col = df.columns[1]
    dist_col = df.columns[2]
    
    address_dict = {}
    
    for _, row in df.iterrows():
        prov = str(row[prov_col]).strip()
        city = str(row[city_col]).strip()
        dist = str(row[dist_col]).strip()
        
        if prov not in address_dict:
            address_dict[prov] = {}
        
        if city not in address_dict[prov]:
            address_dict[prov][city] = []
            
        if dist not in address_dict[prov][city]:
            address_dict[prov][city].append(dist)
            
    with open(json_path, 'w', encoding='utf-8') as f:
        json.dump(address_dict, f, ensure_ascii=False, indent=2)
    
    print(f"Successfully converted Excel to {json_path}")

if __name__ == "__main__":
    convert()
