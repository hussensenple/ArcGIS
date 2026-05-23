import arcpy
import os
import json

class Toolbox(object):
    def __init__(self):
        self.label = "Parcel Operations Toolbox"
        self.alias = "parcel_ops"
        # ربط الـ Tool بالـ Toolbox
        self.tools = [GenerateParcelReport]

class GenerateParcelReport(object):
    def __init__(self):
        self.label = "Generate Parcel Report"
        self.description = "Analyzes parcel and building data to generate a summary report table."
        self.canRunInBackground = False

    def getParameterInfo(self):
        # 1. طبقة قطع الأراضي (Parcel Layer)
        param0 = arcpy.Parameter(
            displayName="Parcel Layer",
            name="parcel_layer",
            datatype="GPFeatureLayer",
            parameterType="Required",
            direction="Input")
        param0.filter.list = ["Polygon"]

        # 2. حقل اسم قطعة الأرض (Parcel Name Field)
        param1 = arcpy.Parameter(
            displayName="Parcel Name Field",
            name="parcel_name_field",
            datatype="Field",
            parameterType="Required",
            direction="Input")
        param1.parameterDependencies = [param0.name]

        # 3. طبقة المباني (Building Layer)
        param2 = arcpy.Parameter(
            displayName="Building Layer",
            name="building_layer",
            datatype="GPFeatureLayer",
            parameterType="Required",
            direction="Input")
        param2.filter.list = ["Polygon"]

        # 4. حقل كود المبنى (Building Code Field)
        param3 = arcpy.Parameter(
            displayName="Building Code Field",
            name="building_code_field",
            datatype="Field",
            parameterType="Required",
            direction="Input")
        param3.parameterDependencies = [param2.name]
        
        # 5. حقل الاستخدام الرئيسي (Primary Use Field)
        param4 = arcpy.Parameter(
            displayName="Primary Use Field",
            name="primary_use_field",
            datatype="Field",
            parameterType="Required",
            direction="Input")
        param4.parameterDependencies = [param2.name]

        # 6. الجدول الناتج (Output Table)
        param5 = arcpy.Parameter(
            displayName="Output Table",
            name="output_table",
            datatype="DETable",
            parameterType="Required",
            direction="Output")

        # 7. Bonus 1: طريقة التعامل مع الجدول (Overwrite or Append)
        param6 = arcpy.Parameter(
            displayName="Operation Mode",
            name="operation_mode",
            datatype="GPString",
            parameterType="Required",
            direction="Input")
        param6.filter.list = ["Overwrite", "Append"]
        param6.value = "Overwrite"

        # 8. Bonus 2: مخرجات بصيغة JSON 
        param7 = arcpy.Parameter(
            displayName="Output JSON Report",
            name="output_json",
            datatype="GPString",
            parameterType="Derived", # Derived لأنها نتيجة نصية مش مسار لملف
            direction="Output")

        return [param0, param1, param2, param3, param4, param5, param6, param7]

    def isLicensed(self):
        return True

    def updateParameters(self, parameters):
        return

    def updateMessages(self, parameters):
        return

    def execute(self, parameters, messages):
        # سحب قيم البارامترز
        parcel_layer = parameters[0].valueAsText
        parcel_name_field = parameters[1].valueAsText
        building_layer = parameters[2].valueAsText
        bldg_code_field = parameters[3].valueAsText
        use_field = parameters[4].valueAsText
        output_table = parameters[5].valueAsText
        op_mode = parameters[6].valueAsText

        arcpy.AddMessage("Initializing analysis...")

        # --- التعامل مع الجدول (Bonus 1 & Requirements) ---
        out_workspace, out_tablename = os.path.split(output_table)
        table_exists = arcpy.Exists(output_table)

        if table_exists:
            if op_mode == "Overwrite":
                arcpy.AddWarning(f"Table '{out_tablename}' already exists. Overwriting...")
                arcpy.management.Delete(output_table)
                table_exists = False
            else:
                arcpy.AddMessage(f"Table '{out_tablename}' exists. Appending new records...")

        # إنشاء الجدول وإضافة الحقول إذا لم يكن موجوداً
        if not table_exists:
            arcpy.AddMessage("Creating output table and fields...")
            arcpy.management.CreateTable(out_workspace, out_tablename)
            arcpy.management.AddField(output_table, "Parcel_Name", "TEXT")
            # الحجم 2000 عشان يستوعب أكواد كتير لو قطعة الأرض فيها مباني كتير
            arcpy.management.AddField(output_table, "Inside_Buildings_Code", "TEXT", field_length=2000)
            arcpy.management.AddField(output_table, "Total_Residential_Area", "DOUBLE")
            arcpy.management.AddField(output_table, "Total_Commercial_Area", "DOUBLE")

        # --- قراءة طبقة المباني في الذاكرة ---
        arcpy.AddMessage("Reading building geometries and attributes...")
        buildings = []
        bldg_fields = ["SHAPE@", bldg_code_field, use_field]
        
        try:
            with arcpy.da.SearchCursor(building_layer, bldg_fields) as b_cursor:
                for row in b_cursor:
                    if row[0] is not None:
                        # حساب المساحة بالمتر المربع بشكل مباشر من خصائص الـ Geometry
                        area_sqm = row[0].getArea("GEODESIC", "SQUAREMETERS")
                        buildings.append({
                            "geom": row[0],
                            "code": str(row[1]) if row[1] else "N/A",
                            "use": str(row[2]).lower().strip() if row[2] else "",
                            "area": area_sqm
                        })
        except Exception as e:
            arcpy.AddError(f"Error reading building layer: {str(e)}")
            return

        # --- التحليل المكاني وحساب المساحات ---
        arcpy.AddMessage("Analyzing spatial relationships and calculating areas...")
        report_data = [] 
        insert_fields = ["Parcel_Name", "Inside_Buildings_Code", "Total_Residential_Area", "Total_Commercial_Area"]
        
        try:
            # دمج الـ InsertCursor مع الـ SearchCursor لتقليل استهلاك الذاكرة
            with arcpy.da.InsertCursor(output_table, insert_fields) as i_cursor:
                with arcpy.da.SearchCursor(parcel_layer, ["SHAPE@", parcel_name_field]) as p_cursor:
                    for p_row in p_cursor:
                        p_geom = p_row[0]
                        p_name = str(p_row[1]) if p_row[1] else "Unknown"
                        
                        bldg_codes = []
                        res_area = 0.0
                        com_area = 0.0
                        
                        if p_geom is not None:
                            for b in buildings:
                                # العلاقة المكانية: هل قطعة الأرض تحتوي على المبنى؟
                                if p_geom.contains(b["geom"]):
                                    bldg_codes.append(b["code"])
                                    
                                    # التصفية بناءً على نوع الاستخدام وحساب المساحات
                                    if b["use"] == "resd":
                                        res_area += b["area"]
                                    elif b["use"] == "com":
                                        com_area += b["area"]
                        
                        codes_str = ", ".join(bldg_codes) if bldg_codes else "None"
                        
                        # إدراج البيانات في الجدول
                        i_cursor.insertRow((p_name, codes_str, res_area, com_area))
                        
                        # تجميع البيانات للـ JSON
                        report_data.append({
                            "Parcel_Name": p_name,
                            "Inside_Buildings_Code": codes_str,
                            "Total_Residential_Area": round(res_area, 2),
                            "Total_Commercial_Area": round(com_area, 2)
                        })
                        
        except Exception as e:
            arcpy.AddError(f"Error processing parcels: {str(e)}")
            return

        # --- إخراج الـ JSON (Bonus 2) ---
        arcpy.AddMessage("Generating JSON output...")
        json_result = json.dumps(report_data, indent=4)
        parameters[7].value = json_result
        
        # عرض عينة من النتيجة في نافذة الـ Messages 
        arcpy.AddMessage(f"Success! Report Preview (JSON): \n{json_result[:500]}...")
        return