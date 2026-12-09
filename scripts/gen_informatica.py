"""Write the four Informatica PowerCenter 10.4 XML exports of the synthetic estate.

The XML follows the PowerCenter export layout (POWERMART > REPOSITORY > FOLDER > SOURCE / TARGET / MAPPING
(TRANSFORMATION, INSTANCE, CONNECTOR, TARGETLOADORDER, MAPPINGVARIABLE) / CONFIG / SESSION / WORKFLOW).
The files are committed under app/backend/estate/artifacts/informatica/ and uploaded to the UC volume by
scripts/build_estate.py; re-run this only when the spec below changes.

    python scripts/gen_informatica.py
"""
from __future__ import annotations

import hashlib
import pathlib
from xml.sax.saxutils import quoteattr

OUT = pathlib.Path(__file__).resolve().parents[1] / "app" / "backend" / "estate" / "artifacts" / "informatica"

DT = {"S": ("varchar2", "string"), "N": ("number", "decimal"), "D": ("date", "date/time"), "I": ("number", "integer")}


def uuid(*parts: str) -> str:
    h = hashlib.md5("|".join(parts).encode()).hexdigest()
    return f"{h[:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:32]}"


def source_xml(name: str, dbd: str, desc: str, fields: list[tuple]) -> str:
    out = [f'    <SOURCE BUSINESSNAME="" DATABASETYPE="Oracle" DBDNAME="{dbd}" DESCRIPTION={quoteattr(desc)} NAME="{name}" '
           f'OBJECTVERSION="1" OWNERNAME="STG" VERSIONNUMBER="3">']
    off = 0
    for i, (fname, t, prec, key, nullable, fdesc) in enumerate(fields, 1):
        dtype = DT[t][0]
        out.append(f'        <SOURCEFIELD BUSINESSNAME="" DATATYPE="{dtype}" DESCRIPTION={quoteattr(fdesc)} FIELDNUMBER="{i}" '
                   f'FIELDPROPERTY="0" FIELDTYPE="ELEMITEM" HIDDEN="NO" KEYTYPE="{key}" LENGTH="0" LEVEL="0" NAME="{fname}" '
                   f'NULLABLE="{nullable}" OCCURS="0" OFFSET="{off}" PHYSICALLENGTH="{prec}" PHYSICALOFFSET="{off}" PICTURETEXT="" '
                   f'PRECISION="{prec}" SCALE="{2 if t == "N" else 0}" USAGE_FLAGS=""/>')
        off += int(prec)
    out.append("    </SOURCE>")
    return "\n".join(out)


def target_xml(name: str, desc: str, fields: list[tuple]) -> str:
    out = [f'    <TARGET BUSINESSNAME="" CONSTRAINT="" DATABASETYPE="Oracle" DESCRIPTION={quoteattr(desc)} NAME="{name}" '
           f'OBJECTVERSION="1" TABLEOPTIONS="" VERSIONNUMBER="2">']
    for i, (fname, t, prec, key, nullable) in enumerate(fields, 1):
        out.append(f'        <TARGETFIELD BUSINESSNAME="" DATATYPE="{DT[t][0]}" DESCRIPTION="" FIELDNUMBER="{i}" KEYTYPE="{key}" '
                   f'NAME="{fname}" NULLABLE="{nullable}" PICTURETEXT="" PRECISION="{prec}" SCALE="{2 if t == "N" else 0}"/>')
    out.append("    </TARGET>")
    return "\n".join(out)


def tf(name: str, porttype: str, t: str = "S", prec: int = 10, expr: str | None = None, exprtype: str = "GENERAL",
       group: str | None = None, default: str = "") -> dict:
    return {"name": name, "porttype": porttype, "t": t, "prec": prec, "expr": expr, "exprtype": exprtype, "group": group,
            "default": default}


def transformation_xml(tr: dict) -> str:
    out = [f'        <TRANSFORMATION DESCRIPTION={quoteattr(tr.get("desc", ""))} NAME="{tr["name"]}" OBJECTVERSION="1" '
           f'REUSABLE="NO" TYPE="{tr["type"]}" VERSIONNUMBER="{tr.get("version", 1)}">']
    for g in tr.get("groups", []):
        out.append(f'            <GROUP DESCRIPTION="" EXPRESSION={quoteattr(g[2])} NAME="{g[0]}" ORDER="{g[3]}" TYPE="{g[1]}"/>')
    for f in tr["fields"]:
        dtype = DT[f["t"]][1]
        extra = ""
        if f["expr"] is not None:
            extra += f' EXPRESSION={quoteattr(f["expr"])} EXPRESSIONTYPE="{f["exprtype"]}"'
        if f["group"]:
            extra += f' GROUP="{f["group"]}"'
        out.append(f'            <TRANSFORMFIELD DATATYPE="{dtype}" DEFAULTVALUE={quoteattr(f["default"])} DESCRIPTION=""{extra} '
                   f'NAME="{f["name"]}" PICTURETEXT="" PORTTYPE="{f["porttype"]}" PRECISION="{f["prec"]}" SCALE="{2 if f["t"] == "N" else 0}"/>')
    for k, v in tr.get("attrs", []):
        out.append(f'            <TABLEATTRIBUTE NAME={quoteattr(k)} VALUE={quoteattr(v)}/>')
    out.append("        </TRANSFORMATION>")
    return "\n".join(out)


def mapping_xml(m: dict, sources: list[tuple], targets: list[tuple]) -> str:
    out = [f'    <MAPPING DESCRIPTION={quoteattr(m["desc"])} ISVALID="YES" NAME="{m["name"]}" OBJECTVERSION="1" VERSIONNUMBER="{m.get("version", 4)}">']
    out += [transformation_xml(t) for t in m["transformations"]]
    for s in sources:
        out.append(f'        <INSTANCE DBDNAME="{s[1]}" DESCRIPTION="" NAME="{s[0]}" TRANSFORMATION_NAME="{s[0]}" '
                   f'TRANSFORMATION_TYPE="Source Definition" TYPE="SOURCE"/>')
    for t in m["transformations"]:
        assoc = ""
        if t["type"] == "Source Qualifier":
            assoc = "".join(f'\n            <ASSOCIATED_SOURCE_INSTANCE NAME="{s}"/>' for s in t["sources"])
            out.append(f'        <INSTANCE DESCRIPTION="" NAME="{t["name"]}" REUSABLE="NO" TRANSFORMATION_NAME="{t["name"]}" '
                       f'TRANSFORMATION_TYPE="Source Qualifier" TYPE="TRANSFORMATION">{assoc}\n        </INSTANCE>')
        else:
            out.append(f'        <INSTANCE DESCRIPTION="" NAME="{t["name"]}" REUSABLE="NO" TRANSFORMATION_NAME="{t["name"]}" '
                       f'TRANSFORMATION_TYPE="{t["type"]}" TYPE="TRANSFORMATION"/>')
    for t in targets:
        out.append(f'        <INSTANCE DESCRIPTION="" NAME="{t[0]}" TRANSFORMATION_NAME="{t[0]}" '
                   f'TRANSFORMATION_TYPE="Target Definition" TYPE="TARGET"/>')
    types = {s[0]: "Source Definition" for s in sources}
    types.update({t[0]: "Target Definition" for t in targets})
    types.update({t["name"]: t["type"] for t in m["transformations"]})
    for frm, to, pairs in m["links"]:
        for ff, tfld in pairs:
            out.append(f'        <CONNECTOR FROMFIELD="{ff}" FROMINSTANCE="{frm}" FROMINSTANCETYPE="{types[frm]}" '
                       f'TOFIELD="{tfld}" TOINSTANCE="{to}" TOINSTANCETYPE="{types[to]}"/>')
    for i, t in enumerate(targets, 1):
        out.append(f'        <TARGETLOADORDER ORDER="{i}" TARGETINSTANCE="{t[0]}"/>')
    for v in m.get("variables", []):
        out.append(f'        <MAPPINGVARIABLE AGGFUNCTION="MAX" DATATYPE="string" DEFAULTVALUE={quoteattr(v[1])} DESCRIPTION={quoteattr(v[2])} '
                   f'ISEXPRESSIONVARIABLE="NO" ISPARAM="YES" NAME="{v[0]}" PRECISION="10" SCALE="0" USERDEFINED="YES"/>')
    out.append("    </MAPPING>")
    return "\n".join(out)


def session_xml(wf: dict, m: dict, targets: list[tuple]) -> str:
    s = wf["session"]
    out = [f'    <SESSION DESCRIPTION={quoteattr(s["desc"])} ISVALID="YES" MAPPINGNAME="{m["name"]}" NAME="{s["name"]}" '
           f'REUSABLE="YES" SORTORDER="Binary" VERSIONNUMBER="2">']
    for t in m["transformations"]:
        out.append(f'        <SESSTRANSFORMATIONINST ISREPARTITIONPOINT="NO" PIPELINE="1" SINSTANCENAME="{t["name"]}" STAGE="1" '
                   f'TRANSFORMATIONNAME="{t["name"]}" TRANSFORMATIONTYPE="{t["type"]}"/>')
    for t in targets:
        pre = s.get("pre_sql", {}).get(t[0], "")
        out.append(f'        <SESSIONEXTENSION NAME="Relational Writer" SINSTANCENAME="{t[0]}" SUBTYPE="Relational Writer" '
                   f'TRANSFORMATIONTYPE="Target Definition" TYPE="WRITER">')
        out.append(f'            <CONNECTIONREFERENCE CNXREFNAME="DB Connection" CONNECTIONNAME="{s["target_connection"]}" '
                   f'CONNECTIONNUMBER="1" CONNECTIONSUBTYPE="Oracle" CONNECTIONTYPE="Relational" VARIABLE=""/>')
        out.append(f'            <ATTRIBUTE NAME="Target load type" VALUE="Normal"/>')
        out.append(f'            <ATTRIBUTE NAME="Pre SQL" VALUE={quoteattr(pre)}/>')
        out.append(f'            <ATTRIBUTE NAME="Truncate target table option" VALUE="{s.get("truncate", {}).get(t[0], "NO")}"/>')
        out.append("        </SESSIONEXTENSION>")
    out.append(f'        <ATTRIBUTE NAME="Treat source rows as" VALUE="{s.get("treat_rows", "Insert")}"/>')
    out.append(f'        <ATTRIBUTE NAME="Parameter Filename" VALUE={quoteattr(s.get("param_file", ""))}/>')
    out.append(f'        <ATTRIBUTE NAME="Source connection" VALUE="{s["source_connection"]}"/>')
    out.append("    </SESSION>")
    return "\n".join(out)


def workflow_xml(wf: dict) -> str:
    s = wf["session"]
    return "\n".join([
        f'    <WORKFLOW DESCRIPTION={quoteattr(wf["desc"])} ISENABLED="YES" ISRUNNABLESERVICE="NO" ISSERVICE="NO" ISVALID="YES" '
        f'NAME="{wf["name"]}" REUSABLE_SCHEDULER="YES" SCHEDULERNAME="{wf["scheduler"]}" SERVERNAME="IS_STRYKER_PROD" '
        f'SERVER_DOMAINNAME="DOM_STRYKER_PROD" VERSIONNUMBER="3">',
        '        <TASK DESCRIPTION="" NAME="Start" REUSABLE="NO" TYPE="Start" VERSIONNUMBER="1"/>',
        '        <TASKINSTANCE DESCRIPTION="" ISENABLED="YES" NAME="Start" REUSABLE="NO" TASKNAME="Start" TASKTYPE="Start"/>',
        f'        <TASKINSTANCE DESCRIPTION="" FAIL_PARENT_IF_INSTANCE_FAILS="YES" ISENABLED="YES" NAME="{s["name"]}" '
        f'REUSABLE="YES" TASKNAME="{s["name"]}" TASKTYPE="Session" TREAT_INPUTLINK_AS_AND="YES"/>',
        f'        <WORKFLOWLINK CONDITION="" FROMTASK="Start" TOTASK="{s["name"]}"/>',
        f'        <WORKFLOWVARIABLE DATATYPE="date/time" DEFAULTVALUE="" DESCRIPTION="The time this task started" '
        f'ISNULL="NO" ISPERSISTENT="NO" NAME="${s["name"]}.StartTime" USERDEFINED="NO"/>',
        '        <ATTRIBUTE NAME="Parameter Filename" VALUE=""/>',
        f'        <ATTRIBUTE NAME="Workflow Log File Name" VALUE="{wf["name"]}.log"/>',
        "    </WORKFLOW>",
    ])


def document(wf: dict) -> str:
    m = wf["mapping"]
    body = [source_xml(*s) for s in wf["sources"]] + [target_xml(*t) for t in wf["targets"]]
    body.append(mapping_xml(m, wf["sources"], wf["targets"]))
    body.append('    <CONFIG DESCRIPTION="Default session configuration object" ISDEFAULT="YES" NAME="default_session_config" VERSIONNUMBER="1">\n'
                '        <ATTRIBUTE NAME="Stop on errors" VALUE="1"/>\n        <ATTRIBUTE NAME="Override tracing" VALUE="Normal"/>\n    </CONFIG>')
    body.append(f'    <SCHEDULER DESCRIPTION="" NAME="{wf["scheduler"]}" REUSABLE="YES" VERSIONNUMBER="1">\n'
                f'        <SCHEDULEINFO SCHEDULETYPE="RUNEVERY"><STARTOPTIONS STARTDATE="01/06/2020" STARTTIME="{wf["start_time"]}"/>'
                f'<SCHEDULEOPTIONS><RECURRING DAYS="1" HOURS="0" MINUTES="0"/></SCHEDULEOPTIONS></SCHEDULEINFO>\n    </SCHEDULER>')
    body.append(session_xml(wf, m, wf["targets"]))
    body.append(workflow_xml(wf))
    folder = wf["folder"]
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE POWERMART SYSTEM "powrmart.dtd">\n'
        f'<POWERMART CREATION_DATE="{wf["exported"]}" REPOSITORY_VERSION="187.96">\n'
        '<REPOSITORY NAME="REP_STRYKER_PROD" VERSION="187" CODEPAGE="UTF-8" DATABASETYPE="Oracle">\n'
        f'<FOLDER NAME="{folder[0]}" GROUP="" OWNER="infa_admin" SHARED="NOTSHARED" DESCRIPTION={quoteattr(folder[1])} '
        f'PERMISSIONS="rwx---r--" UUID="{uuid(folder[0])}">\n' + "\n".join(body) + "\n</FOLDER>\n</REPOSITORY>\n</POWERMART>\n")


def same(*names: str) -> list[tuple[str, str]]:
    return [(n, n) for n in names]


# ================================================================================================== 1. customer dim
KNA1 = [("KUNNR", "S", 10, "PRIMARY KEY", "NOTNULL", "Customer number"), ("NAME1", "S", 35, "NOT A KEY", "NULL", "Name"),
        ("LAND1", "S", 3, "NOT A KEY", "NULL", "Country"), ("REGIO", "S", 3, "NOT A KEY", "NULL", "Region"),
        ("KTOKD", "S", 4, "NOT A KEY", "NULL", "Account group"), ("VKORG", "S", 4, "NOT A KEY", "NULL", "Sales org"),
        ("ERDAT", "D", 19, "NOT A KEY", "NULL", "Created on"), ("LOEVM", "S", 1, "NOT A KEY", "NULL", "Deletion flag")]
W_CUSTOMER_D = [("CUSTOMER_WID", "I", 10, "PRIMARY KEY", "NOTNULL"), ("CUSTOMER_NUM", "S", 10, "NOT A KEY", "NOTNULL"),
                ("CUSTOMER_NAME", "S", 60, "NOT A KEY", "NULL"), ("COUNTRY_CODE", "S", 3, "NOT A KEY", "NULL"),
                ("REGION_CODE", "S", 3, "NOT A KEY", "NULL"), ("ACCOUNT_GROUP", "S", 4, "NOT A KEY", "NULL"),
                ("SALES_ORG", "S", 4, "NOT A KEY", "NULL"), ("W_INSERT_DT", "D", 19, "NOT A KEY", "NULL"),
                ("W_UPDATE_DT", "D", 19, "NOT A KEY", "NULL")]

CUSTOMER_DIM = {
    "name": "wf_O2C_CUSTOMER_DIM", "folder": ("O2C_DW", "Order-to-Cash data warehouse loads (Oracle DW O2C_DW)"),
    "exported": "11/18/2025 02:14:33", "scheduler": "SCH_NIGHTLY_0200", "start_time": "02:00:00",
    "desc": "Nightly load of the conformed customer dimension from SAP KNA1 staging",
    "sources": [("STG_KNA1", "SAP_STG", "SAP ECC customer master (KNA1) staged nightly as a full snapshot", KNA1)],
    "targets": [("W_CUSTOMER_D", "Conformed customer dimension (SCD type 1) with an unspecified member -1", W_CUSTOMER_D)],
    "mapping": {
        "name": "m_O2C_W_CUSTOMER_D", "desc": "Cleanse KNA1, look up the existing surrogate key, insert new / update changed customers (SCD1)",
        "transformations": [
            {"name": "SQ_STG_KNA1", "type": "Source Qualifier", "sources": ["STG_KNA1"],
             "fields": [tf(f[0], "INPUT/OUTPUT", f[1], f[2]) for f in KNA1],
             "attrs": [("Sql Query", ""), ("User Defined Join", ""), ("Source Filter", "STG_KNA1.LOEVM IS NULL"),
                       ("Number Of Sorted Ports", "0"), ("Select Distinct", "NO")]},
            {"name": "EXP_CUSTOMER_CLEANSE", "type": "Expression", "desc": "Trim keys, standardise case and default missing regions",
             "fields": [tf("KUNNR", "INPUT"), tf("NAME1", "INPUT", prec=35), tf("LAND1", "INPUT", prec=3), tf("REGIO", "INPUT", prec=3),
                        tf("KTOKD", "INPUT", prec=4), tf("VKORG", "INPUT", prec=4),
                        tf("o_CUSTOMER_NUM", "OUTPUT", expr="LTRIM(RTRIM(KUNNR))"),
                        tf("o_CUSTOMER_NAME", "OUTPUT", prec=60, expr="INITCAP(NAME1)"),
                        tf("o_COUNTRY_CODE", "OUTPUT", prec=3, expr="UPPER(LAND1)"),
                        tf("o_REGION_CODE", "OUTPUT", prec=3, expr="IIF(ISNULL(REGIO), 'NA', REGIO)"),
                        tf("o_ACCOUNT_GROUP", "OUTPUT", prec=4, expr="KTOKD"),
                        tf("o_SALES_ORG", "OUTPUT", prec=4, expr="VKORG"),
                        tf("o_LOAD_DT", "OUTPUT", "D", 19, expr="SESSSTARTTIME")]},
            {"name": "LKP_W_CUSTOMER_D", "type": "Lookup Procedure", "desc": "Existing surrogate key for the customer number",
             "fields": [tf("CUSTOMER_WID", "LOOKUP/OUTPUT", "I"), tf("CUSTOMER_NUM", "LOOKUP"), tf("IN_CUSTOMER_NUM", "INPUT")],
             "attrs": [("Lookup Sql Override", ""), ("Lookup table name", "W_CUSTOMER_D"), ("Lookup condition", "CUSTOMER_NUM = IN_CUSTOMER_NUM"),
                       ("Connection Information", "$Target"), ("Lookup caching enabled", "YES"),
                       ("Lookup policy on multiple match", "Use Last Value")]},
            {"name": "UPD_CUSTOMER_SCD1", "type": "Update Strategy", "desc": "Insert new customers, overwrite changed attributes (type 1)",
             "fields": [tf("LKP_CUSTOMER_WID", "INPUT/OUTPUT", "I"), tf("CUSTOMER_NUM", "INPUT/OUTPUT"), tf("CUSTOMER_NAME", "INPUT/OUTPUT", prec=60),
                        tf("COUNTRY_CODE", "INPUT/OUTPUT", prec=3), tf("REGION_CODE", "INPUT/OUTPUT", prec=3),
                        tf("ACCOUNT_GROUP", "INPUT/OUTPUT", prec=4), tf("SALES_ORG", "INPUT/OUTPUT", prec=4), tf("LOAD_DT", "INPUT/OUTPUT", "D", 19)],
             "attrs": [("Update Strategy Expression", "IIF(ISNULL(LKP_CUSTOMER_WID), DD_INSERT, DD_UPDATE)"), ("Forward Rejected Rows", "YES")]},
            {"name": "SEQ_CUSTOMER_WID", "type": "Sequence", "desc": "Surrogate key generator",
             "fields": [tf("NEXTVAL", "OUTPUT", "I"), tf("CURRVAL", "OUTPUT", "I")],
             "attrs": [("Start Value", "1001"), ("Increment By", "1"), ("End Value", "9999999999"), ("Current Value", "1025"),
                       ("Cycle", "NO"), ("Reset", "NO")]},
            {"name": "EXP_ASSIGN_WID", "type": "Expression", "desc": "Keep the existing key, take the next sequence value for new customers",
             "fields": [tf("LKP_CUSTOMER_WID", "INPUT", "I"), tf("NEXTVAL", "INPUT", "I"),
                        tf("o_CUSTOMER_WID", "OUTPUT", "I", expr="IIF(ISNULL(LKP_CUSTOMER_WID), NEXTVAL, LKP_CUSTOMER_WID)")]},
        ],
        "links": [
            ("STG_KNA1", "SQ_STG_KNA1", same(*[f[0] for f in KNA1])),
            ("SQ_STG_KNA1", "EXP_CUSTOMER_CLEANSE", same("KUNNR", "NAME1", "LAND1", "REGIO", "KTOKD", "VKORG")),
            ("EXP_CUSTOMER_CLEANSE", "LKP_W_CUSTOMER_D", [("o_CUSTOMER_NUM", "IN_CUSTOMER_NUM")]),
            ("LKP_W_CUSTOMER_D", "UPD_CUSTOMER_SCD1", [("CUSTOMER_WID", "LKP_CUSTOMER_WID")]),
            ("EXP_CUSTOMER_CLEANSE", "UPD_CUSTOMER_SCD1", [("o_CUSTOMER_NUM", "CUSTOMER_NUM"), ("o_CUSTOMER_NAME", "CUSTOMER_NAME"),
                                                           ("o_COUNTRY_CODE", "COUNTRY_CODE"), ("o_REGION_CODE", "REGION_CODE"),
                                                           ("o_ACCOUNT_GROUP", "ACCOUNT_GROUP"), ("o_SALES_ORG", "SALES_ORG"),
                                                           ("o_LOAD_DT", "LOAD_DT")]),
            ("UPD_CUSTOMER_SCD1", "EXP_ASSIGN_WID", [("LKP_CUSTOMER_WID", "LKP_CUSTOMER_WID")]),
            ("SEQ_CUSTOMER_WID", "EXP_ASSIGN_WID", [("NEXTVAL", "NEXTVAL")]),
            ("EXP_ASSIGN_WID", "W_CUSTOMER_D", [("o_CUSTOMER_WID", "CUSTOMER_WID")]),
            ("UPD_CUSTOMER_SCD1", "W_CUSTOMER_D", same("CUSTOMER_NUM", "CUSTOMER_NAME", "COUNTRY_CODE", "REGION_CODE", "ACCOUNT_GROUP",
                                                        "SALES_ORG") + [("LOAD_DT", "W_INSERT_DT"), ("LOAD_DT", "W_UPDATE_DT")]),
        ],
    },
    "session": {"name": "s_m_O2C_W_CUSTOMER_D", "desc": "Customer dimension session", "source_connection": "ORA_SAP_STG",
                "target_connection": "ORA_DW_O2C", "treat_rows": "Data driven",
                "pre_sql": {"W_CUSTOMER_D": "INSERT INTO W_CUSTOMER_D (CUSTOMER_WID, CUSTOMER_NUM, CUSTOMER_NAME, COUNTRY_CODE, REGION_CODE, ACCOUNT_GROUP, SALES_ORG) "
                                            "SELECT -1, 'UNSPECIFIED', 'Unspecified customer', 'NA', 'NA', 'NA', 'NA' FROM DUAL "
                                            "WHERE NOT EXISTS (SELECT 1 FROM W_CUSTOMER_D WHERE CUSTOMER_WID = -1)"}},
}

# ================================================================================================== 2. sales order fact
VBAK = [("VBELN", "S", 10, "PRIMARY KEY", "NOTNULL", "Sales document"), ("AUART", "S", 4, "NOT A KEY", "NULL", "Document type"),
        ("ERDAT", "D", 19, "NOT A KEY", "NULL", "Created on"), ("KUNNR", "S", 10, "NOT A KEY", "NULL", "Sold-to"),
        ("VKORG", "S", 4, "NOT A KEY", "NULL", "Sales org"), ("WAERK", "S", 5, "NOT A KEY", "NULL", "Currency"),
        ("ABSTK", "S", 1, "NOT A KEY", "NULL", "Overall rejection status")]
VBAP = [("VBELN", "S", 10, "PRIMARY KEY", "NOTNULL", "Sales document"), ("POSNR", "S", 6, "PRIMARY KEY", "NOTNULL", "Item"),
        ("MATNR", "S", 18, "NOT A KEY", "NULL", "Material"), ("KWMENG", "N", 15, "NOT A KEY", "NULL", "Order quantity"),
        ("NETWR", "N", 15, "NOT A KEY", "NULL", "Net value"), ("WERKS", "S", 4, "NOT A KEY", "NULL", "Plant"),
        ("ABGRU", "S", 2, "NOT A KEY", "NULL", "Reason for rejection")]
W_SALES_ORDER_F = [("ORDER_LINE_WID", "I", 10, "PRIMARY KEY", "NOTNULL"), ("ORDER_NUM", "S", 10, "NOT A KEY", "NOTNULL"),
                   ("LINE_NUM", "S", 6, "NOT A KEY", "NOTNULL"), ("ORDER_DT", "D", 19, "NOT A KEY", "NULL"),
                   ("CUSTOMER_WID", "I", 10, "NOT A KEY", "NOTNULL"), ("CUSTOMER_NUM", "S", 10, "NOT A KEY", "NULL"),
                   ("MATERIAL_NUM", "S", 18, "NOT A KEY", "NOTNULL"), ("PLANT_CODE", "S", 4, "NOT A KEY", "NULL"),
                   ("ORDER_QTY", "N", 15, "NOT A KEY", "NULL"), ("NET_AMT_DOC", "N", 15, "NOT A KEY", "NULL"),
                   ("DOC_CURR_CODE", "S", 5, "NOT A KEY", "NULL"), ("NET_AMT_USD", "N", 15, "NOT A KEY", "NULL"),
                   ("ORDER_TYPE", "S", 4, "NOT A KEY", "NULL"), ("RETURN_FLG", "S", 1, "NOT A KEY", "NULL"),
                   ("W_INSERT_DT", "D", 19, "NOT A KEY", "NULL")]
W_SALES_ORDER_ERR = [("ORDER_NUM", "S", 10, "NOT A KEY", "NOTNULL"), ("LINE_NUM", "S", 6, "NOT A KEY", "NOTNULL"),
                     ("ORDER_DT", "D", 19, "NOT A KEY", "NULL"), ("CUSTOMER_NUM", "S", 10, "NOT A KEY", "NULL"),
                     ("ERROR_CODE", "S", 30, "NOT A KEY", "NULL"), ("ERROR_TEXT", "S", 200, "NOT A KEY", "NULL")]
SQ_SO_PORTS = [("VBELN", "S", 10), ("AUART", "S", 4), ("ERDAT", "D", 19), ("KUNNR", "S", 10), ("WAERK", "S", 5), ("ABSTK", "S", 1),
               ("POSNR", "S", 6), ("MATNR", "S", 18), ("KWMENG", "N", 15), ("NETWR", "N", 15), ("WERKS", "S", 4), ("ABGRU", "S", 2)]
RTR_PORTS = [("VBELN", "S", 10), ("POSNR", "S", 6), ("ERDAT", "D", 19), ("CUSTOMER_NUM", "S", 10), ("MATNR", "S", 18), ("WERKS", "S", 4),
             ("CUSTOMER_WID", "I", 10), ("ORDER_QTY", "N", 15), ("NET_AMT_DOC", "N", 15), ("WAERK", "S", 5), ("NET_AMT_USD", "N", 15),
             ("AUART", "S", 4), ("RETURN_FLG", "S", 1), ("LOAD_DT", "D", 19)]

SALES_ORDER_FACT = {
    "name": "wf_O2C_SALES_ORDER_FACT", "folder": ("O2C_DW", "Order-to-Cash data warehouse loads (Oracle DW O2C_DW)"),
    "exported": "11/18/2025 02:16:05", "scheduler": "SCH_NIGHTLY_0230", "start_time": "02:30:00",
    "desc": "Nightly load of open and closed sales order lines (orders and returns) into the sales order fact",
    "sources": [("STG_VBAK", "SAP_STG", "SAP ECC sales document headers (VBAK) staged nightly", VBAK),
                ("STG_VBAP", "SAP_STG", "SAP ECC sales document items (VBAP) staged nightly", VBAP)],
    "targets": [("W_SALES_ORDER_F", "Sales order line fact in document currency and USD", W_SALES_ORDER_F),
                ("W_SALES_ORDER_ERR", "Order lines rejected by validation", W_SALES_ORDER_ERR)],
    "mapping": {
        "name": "m_O2C_W_SALES_ORDER_F",
        "desc": "Join header/item, drop cancelled and rejected lines, resolve the customer key (unspecified = -1), convert to USD at the order-date daily rate, route invalid lines to the error table",
        "variables": [("$$LOAD_FROM_DT", "2019-01-01", "Earliest order date to load")],
        "transformations": [
            {"name": "SQ_VBAK_VBAP", "type": "Source Qualifier", "sources": ["STG_VBAK", "STG_VBAP"],
             "fields": [tf(p[0], "INPUT/OUTPUT", p[1], p[2]) for p in SQ_SO_PORTS],
             "attrs": [("Sql Query", ""), ("User Defined Join", "STG_VBAK.VBELN = STG_VBAP.VBELN"),
                       ("Source Filter", "STG_VBAK.ERDAT >= TO_DATE('$$LOAD_FROM_DT','YYYY-MM-DD')"), ("Select Distinct", "NO")]},
            {"name": "FIL_VALID_ORDERS", "type": "Filter", "desc": "Keep only order lines that are not cancelled or rejected",
             "fields": [tf(p[0], "INPUT/OUTPUT", p[1], p[2]) for p in SQ_SO_PORTS],
             "attrs": [("Filter Condition", "ABSTK != 'C' AND ISNULL(ABGRU)")]},
            {"name": "EXP_PREP_KEYS", "type": "Expression", "desc": "Trim the customer number for the lookup",
             "fields": [tf("KUNNR", "INPUT"), tf("o_CUSTOMER_NUM", "OUTPUT", expr="LTRIM(RTRIM(KUNNR))")]},
            {"name": "LKP_W_CUSTOMER_D", "type": "Lookup Procedure", "desc": "Customer surrogate key",
             "fields": [tf("CUSTOMER_WID", "LOOKUP/OUTPUT", "I"), tf("CUSTOMER_NUM", "LOOKUP"), tf("IN_CUSTOMER_NUM", "INPUT")],
             "attrs": [("Lookup Sql Override", ""), ("Lookup table name", "W_CUSTOMER_D"), ("Lookup condition", "CUSTOMER_NUM = IN_CUSTOMER_NUM"),
                       ("Connection Information", "$Target"), ("Lookup caching enabled", "YES"), ("Lookup policy on multiple match", "Use Last Value")]},
            {"name": "LKP_FX_RATE", "type": "Lookup Procedure", "desc": "Daily average rate to USD on the order date",
             "fields": [tf("UKURS", "LOOKUP/OUTPUT", "N"), tf("FCURR", "LOOKUP", prec=5), tf("GDATU", "LOOKUP", "D", 19),
                        tf("IN_WAERK", "INPUT", prec=5), tf("IN_ERDAT", "INPUT", "D", 19)],
             "attrs": [("Lookup Sql Override", "SELECT UKURS AS UKURS, FCURR AS FCURR, GDATU AS GDATU FROM STG_TCURR WHERE KURST = 'M' AND TCURR = 'USD'"),
                       ("Lookup table name", "STG_TCURR"), ("Lookup condition", "FCURR = IN_WAERK AND GDATU = IN_ERDAT"),
                       ("Connection Information", "ORA_SAP_STG"), ("Lookup caching enabled", "YES"),
                       ("Lookup policy on multiple match", "Report Error")]},
            {"name": "EXP_DERIVE_AMOUNTS", "type": "Expression", "desc": "Default unknown customers, sign returns, convert to USD",
             "fields": [tf("VBELN", "INPUT"), tf("POSNR", "INPUT", prec=6), tf("AUART", "INPUT", prec=4), tf("ERDAT", "INPUT", "D", 19),
                        tf("CUSTOMER_NUM", "INPUT"), tf("MATNR", "INPUT", prec=18), tf("WERKS", "INPUT", prec=4),
                        tf("KWMENG", "INPUT", "N", 15), tf("NETWR", "INPUT", "N", 15), tf("WAERK", "INPUT", prec=5),
                        tf("LKP_CUSTOMER_WID", "INPUT", "I"), tf("LKP_UKURS", "INPUT", "N", 15),
                        tf("o_CUSTOMER_WID", "OUTPUT", "I", expr="IIF(ISNULL(LKP_CUSTOMER_WID), -1, LKP_CUSTOMER_WID)"),
                        tf("o_ORDER_QTY", "OUTPUT", "N", 15, expr="IIF(AUART = 'ZRE', -KWMENG, KWMENG)"),
                        tf("o_NET_AMT_DOC", "OUTPUT", "N", 15, expr="IIF(AUART = 'ZRE', -NETWR, NETWR)"),
                        tf("o_NET_AMT_USD", "OUTPUT", "N", 15, expr="ROUND(IIF(AUART = 'ZRE', -NETWR, NETWR) * IIF(WAERK = 'USD', 1, LKP_UKURS), 2)"),
                        tf("o_RETURN_FLG", "OUTPUT", prec=1, expr="IIF(AUART = 'ZRE', 'Y', 'N')"),
                        tf("o_LOAD_DT", "OUTPUT", "D", 19, expr="SESSSTARTTIME")]},
            {"name": "RTR_VALIDATE_LINE", "type": "Router", "desc": "Lines without a material go to the error table",
             "groups": [("INPUT", "INPUT", "", 1), ("VALID", "OUTPUT", "NOT ISNULL(MATNR)", 2), ("DEFAULT1", "OUTPUT/DEFAULT", "", 3)],
             "fields": [tf(p[0], "INPUT", p[1], p[2], group="INPUT") for p in RTR_PORTS]
                       + [tf(p[0] + "1", "OUTPUT", p[1], p[2], group="VALID") for p in RTR_PORTS]
                       + [tf(p[0] + "3", "OUTPUT", p[1], p[2], group="DEFAULT1") for p in RTR_PORTS]},
            {"name": "EXP_ERROR_ROW", "type": "Expression", "desc": "Error code and text for rejected lines",
             "fields": [tf("VBELN", "INPUT/OUTPUT"), tf("POSNR", "INPUT/OUTPUT", prec=6), tf("ERDAT", "INPUT/OUTPUT", "D", 19),
                        tf("CUSTOMER_NUM", "INPUT/OUTPUT"),
                        tf("o_ERROR_CODE", "OUTPUT", prec=30, expr="'MATERIAL_MISSING'"),
                        tf("o_ERROR_TEXT", "OUTPUT", prec=200, expr="'MATNR is null on the order item'")]},
            {"name": "SEQ_ORDER_LINE_WID", "type": "Sequence", "desc": "Order line surrogate key",
             "fields": [tf("NEXTVAL", "OUTPUT", "I"), tf("CURRVAL", "OUTPUT", "I")],
             "attrs": [("Start Value", "500001"), ("Increment By", "1"), ("Current Value", "500049"), ("Cycle", "NO"), ("Reset", "NO")]},
        ],
        "links": [
            ("STG_VBAK", "SQ_VBAK_VBAP", same("VBELN", "AUART", "ERDAT", "KUNNR", "WAERK", "ABSTK")),
            ("STG_VBAP", "SQ_VBAK_VBAP", same("POSNR", "MATNR", "KWMENG", "NETWR", "WERKS", "ABGRU")),
            ("SQ_VBAK_VBAP", "FIL_VALID_ORDERS", same(*[p[0] for p in SQ_SO_PORTS])),
            ("FIL_VALID_ORDERS", "EXP_PREP_KEYS", same("KUNNR")),
            ("EXP_PREP_KEYS", "LKP_W_CUSTOMER_D", [("o_CUSTOMER_NUM", "IN_CUSTOMER_NUM")]),
            ("FIL_VALID_ORDERS", "LKP_FX_RATE", [("WAERK", "IN_WAERK"), ("ERDAT", "IN_ERDAT")]),
            ("FIL_VALID_ORDERS", "EXP_DERIVE_AMOUNTS", same("VBELN", "POSNR", "AUART", "ERDAT", "MATNR", "WERKS", "KWMENG", "NETWR", "WAERK")),
            ("EXP_PREP_KEYS", "EXP_DERIVE_AMOUNTS", [("o_CUSTOMER_NUM", "CUSTOMER_NUM")]),
            ("LKP_W_CUSTOMER_D", "EXP_DERIVE_AMOUNTS", [("CUSTOMER_WID", "LKP_CUSTOMER_WID")]),
            ("LKP_FX_RATE", "EXP_DERIVE_AMOUNTS", [("UKURS", "LKP_UKURS")]),
            ("EXP_DERIVE_AMOUNTS", "RTR_VALIDATE_LINE", same("VBELN", "POSNR", "ERDAT", "CUSTOMER_NUM", "MATNR", "WERKS", "WAERK", "AUART")
             + [("o_CUSTOMER_WID", "CUSTOMER_WID"), ("o_ORDER_QTY", "ORDER_QTY"), ("o_NET_AMT_DOC", "NET_AMT_DOC"),
                ("o_NET_AMT_USD", "NET_AMT_USD"), ("o_RETURN_FLG", "RETURN_FLG"), ("o_LOAD_DT", "LOAD_DT")]),
            ("SEQ_ORDER_LINE_WID", "W_SALES_ORDER_F", [("NEXTVAL", "ORDER_LINE_WID")]),
            ("RTR_VALIDATE_LINE", "W_SALES_ORDER_F", [("VBELN1", "ORDER_NUM"), ("POSNR1", "LINE_NUM"), ("ERDAT1", "ORDER_DT"),
                                                      ("CUSTOMER_WID1", "CUSTOMER_WID"), ("CUSTOMER_NUM1", "CUSTOMER_NUM"),
                                                      ("MATNR1", "MATERIAL_NUM"), ("WERKS1", "PLANT_CODE"), ("ORDER_QTY1", "ORDER_QTY"),
                                                      ("NET_AMT_DOC1", "NET_AMT_DOC"), ("WAERK1", "DOC_CURR_CODE"),
                                                      ("NET_AMT_USD1", "NET_AMT_USD"), ("AUART1", "ORDER_TYPE"),
                                                      ("RETURN_FLG1", "RETURN_FLG"), ("LOAD_DT1", "W_INSERT_DT")]),
            ("RTR_VALIDATE_LINE", "EXP_ERROR_ROW", [("VBELN3", "VBELN"), ("POSNR3", "POSNR"), ("ERDAT3", "ERDAT"), ("CUSTOMER_NUM3", "CUSTOMER_NUM")]),
            ("EXP_ERROR_ROW", "W_SALES_ORDER_ERR", [("VBELN", "ORDER_NUM"), ("POSNR", "LINE_NUM"), ("ERDAT", "ORDER_DT"),
                                                    ("CUSTOMER_NUM", "CUSTOMER_NUM"), ("o_ERROR_CODE", "ERROR_CODE"), ("o_ERROR_TEXT", "ERROR_TEXT")]),
        ],
    },
    "session": {"name": "s_m_O2C_W_SALES_ORDER_F", "desc": "Sales order fact session (truncate and reload)", "source_connection": "ORA_SAP_STG",
                "target_connection": "ORA_DW_O2C", "treat_rows": "Insert", "param_file": "/opt/infa/params/o2c_sales.par",
                "truncate": {"W_SALES_ORDER_F": "YES", "W_SALES_ORDER_ERR": "YES"}},
}

# ================================================================================================== 3. inventory daily
MCHB = [("WERKS", "S", 4, "PRIMARY KEY", "NOTNULL", "Plant"), ("MATNR", "S", 18, "PRIMARY KEY", "NOTNULL", "Material"),
        ("LGORT", "S", 4, "PRIMARY KEY", "NOTNULL", "Storage location"), ("CHARG", "S", 10, "PRIMARY KEY", "NOTNULL", "Batch"),
        ("CLABS", "N", 15, "NOT A KEY", "NULL", "Unrestricted stock"), ("CSPEM", "N", 15, "NOT A KEY", "NULL", "Blocked stock"),
        ("CINSM", "N", 15, "NOT A KEY", "NULL", "Quality inspection stock")]
MARA = [("MATNR", "S", 18, "PRIMARY KEY", "NOTNULL", "Material"), ("MTART", "S", 4, "NOT A KEY", "NULL", "Material type"),
        ("MAKTX", "S", 40, "NOT A KEY", "NULL", "Description")]
W_INV = [("SNAPSHOT_DT", "D", 19, "PRIMARY KEY", "NOTNULL"), ("PLANT_CODE", "S", 4, "PRIMARY KEY", "NOTNULL"),
         ("MATERIAL_NUM", "S", 18, "PRIMARY KEY", "NOTNULL"), ("SLOC_CODE", "S", 4, "PRIMARY KEY", "NOTNULL"),
         ("UNRESTR_QTY", "N", 15, "NOT A KEY", "NOTNULL"), ("BLOCKED_QTY", "N", 15, "NOT A KEY", "NOTNULL"),
         ("QI_QTY", "N", 15, "NOT A KEY", "NOTNULL"), ("NETTABLE_QTY", "N", 15, "NOT A KEY", "NOTNULL")]

INVENTORY = {
    "name": "wf_INV_DAILY_ONHAND", "folder": ("INV_DW", "Inventory and supply data warehouse loads (Oracle DW INV_DW)"),
    "exported": "11/21/2025 05:40:12", "scheduler": "SCH_DAILY_0500", "start_time": "05:00:00",
    "desc": "Daily on-hand snapshot by plant, material and storage location",
    "sources": [("STG_MCHB", "SAP_STG", "SAP ECC batch stock (MCHB) daily extract", MCHB),
                ("STG_MARA", "SAP_STG", "SAP ECC material master (MARA)", MARA)],
    "targets": [("W_INVENTORY_DAILY_F", "Daily on-hand fact at plant / material / storage location grain", W_INV)],
    "mapping": {
        "name": "m_INV_W_INVENTORY_DAILY_F",
        "desc": "Join batch stock to the material master, drop scrap and non-sellable materials, treat missing quantities as zero, roll batches up to the storage location",
        "variables": [("$$SNAPSHOT_DT", "2026-12-07", "Business date of the snapshot")],
        "transformations": [
            {"name": "SQ_STG_MCHB", "type": "Source Qualifier", "sources": ["STG_MCHB"],
             "fields": [tf(f[0], "INPUT/OUTPUT", f[1], f[2]) for f in MCHB], "attrs": [("Sql Query", ""), ("Source Filter", "")]},
            {"name": "SQ_STG_MARA", "type": "Source Qualifier", "sources": ["STG_MARA"],
             "fields": [tf(f[0], "INPUT/OUTPUT", f[1], f[2]) for f in MARA], "attrs": [("Sql Query", ""), ("Source Filter", "")]},
            {"name": "JNR_STOCK_MATERIAL", "type": "Joiner", "desc": "Material type for every batch (MARA is the master pipeline)",
             "fields": [tf("MATNR_M", "INPUT/OUTPUT/MASTER", prec=18), tf("MTART", "INPUT/OUTPUT/MASTER", prec=4)]
                       + [tf(f[0], "INPUT/OUTPUT", f[1], f[2]) for f in MCHB],
             "attrs": [("Join Condition", "MATNR_M = MATNR"), ("Join Type", "Normal Join"), ("Sorted Input", "NO"),
                       ("Null ordering in master", "Null Is Highest Value")]},
            {"name": "FIL_EXCLUDE_SCRAP", "type": "Filter", "desc": "Drop the scrap storage location and non-sellable material types",
             "fields": [tf(f[0], "INPUT/OUTPUT", f[1], f[2]) for f in MCHB] + [tf("MTART", "INPUT/OUTPUT", prec=4)],
             "attrs": [("Filter Condition", "LGORT != '9000' AND IN(MTART, 'FERT', 'HAWA')")]},
            {"name": "EXP_NULL_HANDLING", "type": "Expression", "desc": "Missing quantities count as zero",
             "fields": [tf("WERKS", "INPUT/OUTPUT", prec=4), tf("MATNR", "INPUT/OUTPUT", prec=18), tf("LGORT", "INPUT/OUTPUT", prec=4),
                        tf("CLABS", "INPUT", "N", 15), tf("CSPEM", "INPUT", "N", 15), tf("CINSM", "INPUT", "N", 15),
                        tf("o_UNRESTR_QTY", "OUTPUT", "N", 15, expr="IIF(ISNULL(CLABS), 0, CLABS)"),
                        tf("o_BLOCKED_QTY", "OUTPUT", "N", 15, expr="IIF(ISNULL(CSPEM), 0, CSPEM)"),
                        tf("o_QI_QTY", "OUTPUT", "N", 15, expr="IIF(ISNULL(CINSM), 0, CINSM)"),
                        tf("o_SNAPSHOT_DT", "OUTPUT", "D", 19, expr="TO_DATE($$SNAPSHOT_DT, 'YYYY-MM-DD')")]},
            {"name": "AGG_ONHAND_BY_SLOC", "type": "Aggregator", "desc": "Roll batches up to plant / material / storage location",
             "fields": [tf("WERKS", "INPUT/OUTPUT", prec=4, exprtype="GROUPBY", expr="WERKS"),
                        tf("MATNR", "INPUT/OUTPUT", prec=18, exprtype="GROUPBY", expr="MATNR"),
                        tf("LGORT", "INPUT/OUTPUT", prec=4, exprtype="GROUPBY", expr="LGORT"),
                        tf("SNAPSHOT_DT", "INPUT/OUTPUT", "D", 19, exprtype="GROUPBY", expr="SNAPSHOT_DT"),
                        tf("UNRESTR_QTY", "INPUT", "N", 15), tf("BLOCKED_QTY", "INPUT", "N", 15), tf("QI_QTY", "INPUT", "N", 15),
                        tf("SUM_UNRESTR_QTY", "OUTPUT", "N", 15, expr="SUM(UNRESTR_QTY)"),
                        tf("SUM_BLOCKED_QTY", "OUTPUT", "N", 15, expr="SUM(BLOCKED_QTY)"),
                        tf("SUM_QI_QTY", "OUTPUT", "N", 15, expr="SUM(QI_QTY)")],
             "attrs": [("Sorted Input", "NO"), ("Aggregator Data Cache Size", "Auto")]},
            {"name": "EXP_NETTABLE", "type": "Expression", "desc": "Nettable stock for MRP = unrestricted + quality inspection",
             "fields": [tf("SUM_UNRESTR_QTY", "INPUT/OUTPUT", "N", 15), tf("SUM_QI_QTY", "INPUT/OUTPUT", "N", 15),
                        tf("o_NETTABLE_QTY", "OUTPUT", "N", 15, expr="SUM_UNRESTR_QTY + SUM_QI_QTY")]},
        ],
        "links": [
            ("STG_MCHB", "SQ_STG_MCHB", same(*[f[0] for f in MCHB])),
            ("STG_MARA", "SQ_STG_MARA", same(*[f[0] for f in MARA])),
            ("SQ_STG_MARA", "JNR_STOCK_MATERIAL", [("MATNR", "MATNR_M"), ("MTART", "MTART")]),
            ("SQ_STG_MCHB", "JNR_STOCK_MATERIAL", same(*[f[0] for f in MCHB])),
            ("JNR_STOCK_MATERIAL", "FIL_EXCLUDE_SCRAP", same(*[f[0] for f in MCHB], "MTART")),
            ("FIL_EXCLUDE_SCRAP", "EXP_NULL_HANDLING", same("WERKS", "MATNR", "LGORT", "CLABS", "CSPEM", "CINSM")),
            ("EXP_NULL_HANDLING", "AGG_ONHAND_BY_SLOC", same("WERKS", "MATNR", "LGORT") + [("o_SNAPSHOT_DT", "SNAPSHOT_DT"),
                                                         ("o_UNRESTR_QTY", "UNRESTR_QTY"), ("o_BLOCKED_QTY", "BLOCKED_QTY"), ("o_QI_QTY", "QI_QTY")]),
            ("AGG_ONHAND_BY_SLOC", "EXP_NETTABLE", same("SUM_UNRESTR_QTY", "SUM_QI_QTY")),
            ("AGG_ONHAND_BY_SLOC", "W_INVENTORY_DAILY_F", [("SNAPSHOT_DT", "SNAPSHOT_DT"), ("WERKS", "PLANT_CODE"), ("MATNR", "MATERIAL_NUM"),
                                                            ("LGORT", "SLOC_CODE"), ("SUM_BLOCKED_QTY", "BLOCKED_QTY")]),
            ("EXP_NETTABLE", "W_INVENTORY_DAILY_F", [("SUM_UNRESTR_QTY", "UNRESTR_QTY"), ("SUM_QI_QTY", "QI_QTY"), ("o_NETTABLE_QTY", "NETTABLE_QTY")]),
        ],
    },
    "session": {"name": "s_m_INV_W_INVENTORY_DAILY_F", "desc": "Daily on-hand session", "source_connection": "ORA_SAP_STG",
                "target_connection": "ORA_DW_INV", "param_file": "/opt/infa/params/inv_daily.par",
                "pre_sql": {"W_INVENTORY_DAILY_F": "DELETE FROM W_INVENTORY_DAILY_F WHERE SNAPSHOT_DT = TO_DATE('$$SNAPSHOT_DT','YYYY-MM-DD')"}},
}

# ================================================================================================== 4. GL balance
BKPF = [("BUKRS", "S", 4, "PRIMARY KEY", "NOTNULL", "Company code"), ("BELNR", "S", 10, "PRIMARY KEY", "NOTNULL", "Document"),
        ("GJAHR", "I", 4, "PRIMARY KEY", "NOTNULL", "Fiscal year"), ("BUDAT", "D", 19, "NOT A KEY", "NULL", "Posting date"),
        ("MONAT", "I", 2, "NOT A KEY", "NULL", "Fiscal period"), ("HWAER", "S", 5, "NOT A KEY", "NULL", "Local currency")]
BSEG = [("BUKRS", "S", 4, "PRIMARY KEY", "NOTNULL", "Company code"), ("BELNR", "S", 10, "PRIMARY KEY", "NOTNULL", "Document"),
        ("GJAHR", "I", 4, "PRIMARY KEY", "NOTNULL", "Fiscal year"), ("BUZEI", "S", 3, "PRIMARY KEY", "NOTNULL", "Line item"),
        ("HKONT", "S", 10, "NOT A KEY", "NULL", "G/L account"), ("SHKZG", "S", 1, "NOT A KEY", "NULL", "Debit/credit"),
        ("DMBTR", "N", 15, "NOT A KEY", "NULL", "Amount in local currency"), ("KUNNR", "S", 10, "NOT A KEY", "NULL", "Customer")]
W_GL = [("COMPANY_CODE", "S", 4, "PRIMARY KEY", "NOTNULL"), ("FISCAL_YEAR", "I", 4, "PRIMARY KEY", "NOTNULL"),
        ("FISCAL_PERIOD", "I", 2, "PRIMARY KEY", "NOTNULL"), ("GL_ACCOUNT", "S", 10, "PRIMARY KEY", "NOTNULL"),
        ("BAL_AMT_LC", "N", 15, "NOT A KEY", "NULL"), ("BAL_AMT_USD", "N", 15, "NOT A KEY", "NULL"), ("LINE_CNT", "I", 10, "NOT A KEY", "NULL")]
SQ_GL = [("BUKRS", "S", 4), ("BELNR", "S", 10), ("GJAHR", "I", 4), ("BUDAT", "D", 19), ("MONAT", "I", 2), ("HWAER", "S", 5),
         ("BUZEI", "S", 3), ("HKONT", "S", 10), ("SHKZG", "S", 1), ("DMBTR", "N", 15)]

GL_BALANCE = {
    "name": "wf_FGL_GL_BALANCE", "folder": ("FIN_DW", "Finance data warehouse loads (Oracle DW FIN_DW)"),
    "exported": "11/25/2025 22:03:48", "scheduler": "SCH_DAILY_0300", "start_time": "03:00:00",
    "desc": "Daily refresh of monthly GL balances (local currency and USD)",
    "sources": [("STG_BKPF", "SAP_STG", "SAP ECC accounting document header (BKPF)", BKPF),
                ("STG_BSEG", "SAP_STG", "SAP ECC accounting document segment (BSEG)", BSEG)],
    "targets": [("W_GL_BALANCE_F", "Monthly GL balance per company code and account", W_GL)],
    "mapping": {
        "name": "m_FGL_W_GL_BALANCE_F",
        "desc": "Sign debits and credits, convert every line to USD at the daily average rate of its posting date, roll up to company code / period / account",
        "transformations": [
            {"name": "SQ_BKPF_BSEG", "type": "Source Qualifier", "sources": ["STG_BKPF", "STG_BSEG"],
             "fields": [tf(p[0], "INPUT/OUTPUT", p[1], p[2]) for p in SQ_GL],
             "attrs": [("Sql Query", ""), ("User Defined Join", "STG_BKPF.BUKRS = STG_BSEG.BUKRS AND STG_BKPF.BELNR = STG_BSEG.BELNR AND STG_BKPF.GJAHR = STG_BSEG.GJAHR"),
                       ("Source Filter", "")]},
            {"name": "EXP_SIGNED_AMOUNTS", "type": "Expression", "desc": "Credits (H) are negative",
             "fields": [tf("SHKZG", "INPUT", prec=1), tf("DMBTR", "INPUT", "N", 15),
                        tf("o_SIGNED_AMT_LC", "OUTPUT", "N", 15, expr="IIF(SHKZG = 'H', -DMBTR, DMBTR)")]},
            {"name": "LKP_FX_DAILY", "type": "Lookup Procedure", "desc": "Daily average rate to USD on the posting date",
             "fields": [tf("UKURS", "LOOKUP/OUTPUT", "N"), tf("FCURR", "LOOKUP", prec=5), tf("GDATU", "LOOKUP", "D", 19),
                        tf("IN_HWAER", "INPUT", prec=5), tf("IN_BUDAT", "INPUT", "D", 19)],
             "attrs": [("Lookup Sql Override", "SELECT UKURS AS UKURS, FCURR AS FCURR, GDATU AS GDATU FROM STG_TCURR WHERE KURST = 'M' AND TCURR = 'USD'"),
                       ("Lookup table name", "STG_TCURR"), ("Lookup condition", "FCURR = IN_HWAER AND GDATU = IN_BUDAT"),
                       ("Connection Information", "ORA_SAP_STG"), ("Lookup caching enabled", "YES"), ("Lookup policy on multiple match", "Report Error")]},
            {"name": "EXP_USD", "type": "Expression", "desc": "Line amount in USD, rounded per line",
             "fields": [tf("BUKRS", "INPUT/OUTPUT", prec=4), tf("GJAHR", "INPUT/OUTPUT", "I", 4), tf("MONAT", "INPUT/OUTPUT", "I", 2),
                        tf("HKONT", "INPUT/OUTPUT", prec=10), tf("BUZEI", "INPUT/OUTPUT", prec=3), tf("HWAER", "INPUT", prec=5),
                        tf("SIGNED_AMT_LC", "INPUT/OUTPUT", "N", 15), tf("LKP_UKURS", "INPUT", "N", 15),
                        tf("o_SIGNED_AMT_USD", "OUTPUT", "N", 15, expr="ROUND(SIGNED_AMT_LC * IIF(HWAER = 'USD', 1, LKP_UKURS), 2)")]},
            {"name": "AGG_GL_BALANCE", "type": "Aggregator", "desc": "Monthly balance per company code and account",
             "fields": [tf("BUKRS", "INPUT/OUTPUT", prec=4, exprtype="GROUPBY", expr="BUKRS"),
                        tf("GJAHR", "INPUT/OUTPUT", "I", 4, exprtype="GROUPBY", expr="GJAHR"),
                        tf("MONAT", "INPUT/OUTPUT", "I", 2, exprtype="GROUPBY", expr="MONAT"),
                        tf("HKONT", "INPUT/OUTPUT", prec=10, exprtype="GROUPBY", expr="HKONT"),
                        tf("BUZEI", "INPUT", prec=3), tf("SIGNED_AMT_LC", "INPUT", "N", 15), tf("SIGNED_AMT_USD", "INPUT", "N", 15),
                        tf("BAL_AMT_LC", "OUTPUT", "N", 15, expr="SUM(SIGNED_AMT_LC)"),
                        tf("BAL_AMT_USD", "OUTPUT", "N", 15, expr="SUM(SIGNED_AMT_USD)"),
                        tf("LINE_CNT", "OUTPUT", "I", 10, expr="COUNT(BUZEI)")],
             "attrs": [("Sorted Input", "NO")]},
        ],
        "links": [
            ("STG_BKPF", "SQ_BKPF_BSEG", same("BUKRS", "BELNR", "GJAHR", "BUDAT", "MONAT", "HWAER")),
            ("STG_BSEG", "SQ_BKPF_BSEG", same("BUZEI", "HKONT", "SHKZG", "DMBTR")),
            ("SQ_BKPF_BSEG", "EXP_SIGNED_AMOUNTS", same("SHKZG", "DMBTR")),
            ("SQ_BKPF_BSEG", "LKP_FX_DAILY", [("HWAER", "IN_HWAER"), ("BUDAT", "IN_BUDAT")]),
            ("SQ_BKPF_BSEG", "EXP_USD", same("BUKRS", "GJAHR", "MONAT", "HKONT", "BUZEI", "HWAER")),
            ("EXP_SIGNED_AMOUNTS", "EXP_USD", [("o_SIGNED_AMT_LC", "SIGNED_AMT_LC")]),
            ("LKP_FX_DAILY", "EXP_USD", [("UKURS", "LKP_UKURS")]),
            ("EXP_USD", "AGG_GL_BALANCE", same("BUKRS", "GJAHR", "MONAT", "HKONT", "BUZEI", "SIGNED_AMT_LC") + [("o_SIGNED_AMT_USD", "SIGNED_AMT_USD")]),
            ("AGG_GL_BALANCE", "W_GL_BALANCE_F", [("BUKRS", "COMPANY_CODE"), ("GJAHR", "FISCAL_YEAR"), ("MONAT", "FISCAL_PERIOD"),
                                                   ("HKONT", "GL_ACCOUNT"), ("BAL_AMT_LC", "BAL_AMT_LC"), ("BAL_AMT_USD", "BAL_AMT_USD"),
                                                   ("LINE_CNT", "LINE_CNT")]),
        ],
    },
    "session": {"name": "s_m_FGL_W_GL_BALANCE_F", "desc": "GL balance session (truncate and reload the open period)",
                "source_connection": "ORA_SAP_STG", "target_connection": "ORA_DW_FIN", "truncate": {"W_GL_BALANCE_F": "YES"}},
}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for wf in (CUSTOMER_DIM, SALES_ORDER_FACT, INVENTORY, GL_BALANCE):
        path = OUT / f"{wf['name']}.xml"
        path.write_text(document(wf), encoding="utf-8")
        print(f"wrote {path.relative_to(OUT.parents[3])} ({path.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
