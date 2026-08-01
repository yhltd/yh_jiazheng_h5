import pandas as pd
import json
import os

def generate():
    input_path = r'D:\yh_soft\yh_jiazheng_h5\需求\2023-03-17最新行政区划.xlsx'
    output_path = r'D:\yh_soft\yh_jiazheng_h5\code\china_regions.json'
    
    print(f"Reading {input_path}...")
    try:
        # 读取Excel
        df = pd.read_excel(input_path)
        
        # 假设Excel列名为 '省', '市', '区' (或类似的)
        # 首先检查列名
        cols = df.columns.tolist()
        print(f"Columns found: {cols}")
        
        # 尝试匹配常见的列名
        prov_col = next((c for c in cols if '省' in c), None)
        city_col = next((c for c in cols if '市' in c), None)
        dist_col = next((c for c in cols if '区' in c or '县' in c), None)
        
        if not all([prov_col, city_col, dist_col]):
            print("Error: Could not find province, city, and district columns.")
            return

        # 构建结构: [ { "name": "省", "cities": [ { "name": "市", "districts": ["区1", "区2"] } ] } ]
        regions = {}
        for _, row in df.iterrows():
            prov = str(row[prov_col]).strip()
            city = str(row[city_col]).strip()
            dist = str(row[dist_col]).strip()
            
            if prov == 'nan' or city == 'nan' or dist == 'nan':
                continue
                
            if prov not in regions:
                regions[prov] = {}
            
            if city not in regions[prov]:
                regions[prov][city] = []
            
            if dist not in regions[prov][city]:
                regions[prov][city].append(dist)

        # 转换为最终列表格式
        final_data = []
        for prov_name, cities_dict in regions.items():
            prov_obj = {
                "name": prov_name,
                "cities": []
            }
            for city_name, districts in cities_dict.items():
                prov_obj["cities"].append({
                    "name": city_name,
                    "districts": districts
                })
            final_data.append(prov_obj)

        with open(output_path, 'w', encoding='utf-8') as f:
            json.dump(final_data, f, ensure_ascii=False, indent=2)
        
        print(f"Successfully generated {output_path} with {len(final_data)} provinces.")

    except Exception as e:
        print(f"Critical Error: {e}")

if __name__ == '__main__':
    generate()
