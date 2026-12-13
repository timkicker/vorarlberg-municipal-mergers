"""Download raw sources into data/raw and record them in data/raw/manifest.json.

Every file gets url, retrieval time, size and sha256, so a later run can tell
whether a source changed. Files already present with the recorded checksum are
skipped, `--force` downloads everything again.
"""

import csv
import datetime
import hashlib
import http.cookiejar
import json
import re
import sys
import time
import urllib.error
import urllib.request
from mergers import paths

UA = "municipal-mergers-research/1.0"  # User-Agent of every request
TIMEOUT = 120  # seconds, plain downloads
SHARE_PAGE_TIMEOUT = 60  # seconds, share page of a Nextcloud share
SHARE_FILE_TIMEOUT = 600  # seconds, file of a Nextcloud share
FIRST_WAIT = 10  # seconds before the first retry, doubled for each further one
COMMUTER_PAUSE = 1  # seconds between the requests per municipality

SOURCES = {
    "boundaries_statat_2026.geojson": (
        "https://www.statistik.at/gs-open/GEODATA/ows?service=WFS&version=1.0.0"
        "&request=GetFeature&typeName=GEODATA:STATISTIK_AUSTRIA_GEM_20260101"
        "&outputFormat=application/json&CQL_FILTER=g_id%20LIKE%20%278%25%27"
    ),
    "boundaries_vogis.geojson": (
        "https://vogis.cnv.at/geoserver/ows?service=WFS&version=1.1.0&request=GetFeature"
        "&srsName=EPSG:31254&typeName=vogis:gemeinden&outputFormat=application/json"
        "&maxFeatures=1000000"
    ),
    "vbg_regional_divisions.csv": (
        "https://data.vorarlberg.gv.at/katalog/regionen/"
        "regsta_vbg_gemeinden_regionale_gliederung.csv"
    ),
    "osm/vbg_admin8.json": (
        "https://overpass-api.de/api/interpreter?data="
        "%5Bout%3Ajson%5D%5Btimeout%3A180%5D%3Barea%5B%22ISO3166-2%22%3D%22AT-8%22%5D"
        "%5Badmin_level%3D4%5D-%3E.v%3Brel%28area.v%29%5B%22boundary%22%3D%22administrative%22%5D"
        "%5B%22admin_level%22%3D%228%22%5D%3Bout%20geom%3B"
    ),
    "gemhh_at_2000_2019.csv": "https://data.statistik.gv.at/data/OGD_gem_basis_quer1_GemHH_BQ_1.csv",
    "gemhh_at_header.csv": "https://data.statistik.gv.at/data/OGD_gem_basis_quer1_GemHH_BQ_1_HEADER.csv",
    # Statistics Austria, overnight stays by accommodation type and state since 1973, CC BY 4.0
    "tour_ua_land.csv": "https://data.statistik.gv.at/data/OGD_touextsai_Tour_UA_1.csv",
    "tour_ua_land_header.csv": "https://data.statistik.gv.at/data/OGD_touextsai_Tour_UA_1_HEADER.csv",
    "tour_ua_land_bl.csv": "https://data.statistik.gv.at/data/OGD_touextsai_Tour_UA_1_C-BBTR-0.csv",
    "tour_ua_land_month.csv": "https://data.statistik.gv.at/data/OGD_touextsai_Tour_UA_1_C-SDB_TIT-0.csv",
    "tour_ua_land_w96.csv": "https://data.statistik.gv.at/data/OGD_touextsai_Tour_UA_1_C-W96-0.csv",
    "gemua_at_2016.csv": "https://data.statistik.gv.at/data/OGD_gem_unterabschn_GHD_UA_7.csv",
    "gemua_at_2017.csv": "https://data.statistik.gv.at/data/OGD_gem_unterabschn_GHD_UA_8.csv",
    "gemua_at_2018.csv": "https://data.statistik.gv.at/data/OGD_gem_unterabschn_GHD_UA_9.csv",
    "gemua_at_2019.csv": "https://data.statistik.gv.at/data/OGD_gem_unterabschn_GHD_UA_10.csv",
    "gemua_at_header.csv": "https://data.statistik.gv.at/data/OGD_gem_unterabschn_GHD_UA_10_HEADER.csv",
    "gemua_at_ua.csv": "https://data.statistik.gv.at/data/OGD_gem_unterabschn_GHD_UA_10_C-VAUAB-0.csv",
    "boundaries_statat_at_2018.geojson": (
        "https://www.statistik.at/gs-open/GEODATA/ows?service=WFS&version=1.0.0"
        "&request=GetFeature&typeName=GEODATA:STATISTIK_AUSTRIA_GEM_20180101"
        "&outputFormat=application/json"
    ),
    "gemua_at_2010.csv": "https://data.statistik.gv.at/data/OGD_gem_unterabschn_GHD_UA_6.csv",
    "gemua_at_2011.csv": "https://data.statistik.gv.at/data/OGD_gem_unterabschn_GHD_UA_5.csv",
    "gemua_at_2012.csv": "https://data.statistik.gv.at/data/OGD_gem_unterabschn_GHD_UA_4.csv",
    "gemua_at_2013.csv": "https://data.statistik.gv.at/data/OGD_gem_unterabschn_GHD_UA_3.csv",
    "gemua_at_2014.csv": "https://data.statistik.gv.at/data/OGD_gem_unterabschn_GHD_UA_2.csv",
    "gemua_at_2015.csv": "https://data.statistik.gv.at/data/OGD_gem_unterabschn_GHD_UA_1.csv",
    "boundaries_statat_at_2014.geojson": (
        "https://www.statistik.at/gs-open/GEODATA/ows?service=WFS&version=1.0.0"
        "&request=GetFeature&typeName=GEODATA:STATISTIK_AUSTRIA_GEM_20140101"
        "&outputFormat=application/json"
    ),
    "boundaries_statat_at_2015.geojson": (
        "https://www.statistik.at/gs-open/GEODATA/ows?service=WFS&version=1.0.0"
        "&request=GetFeature&typeName=GEODATA:STATISTIK_AUSTRIA_GEM_20150101"
        "&outputFormat=application/json"
    ),
    # Austrian address register (BEV), data as of the reference date 01.04.2026, STRASSE.csv and ADRESSE.csv
    "bev_address_register_20260401.zip": "https://data.bev.gv.at/download/Adressregister/Archiv_Adressregister/Adresse_Relationale_Tabellen_Stichtagsdaten_20260401.zip",
    "gv_2025.json": "https://apps.vorarlberg.at/wahlen/data/GV/GV_2025-03-16.json",
    "gv_2020.json": "https://apps.vorarlberg.at/wahlen/data/GV/GV_2020-09-13.json",
    # the state of Vorarlberg, state election 2024 per municipality, same lists everywhere
    "lt_2024.json": "https://apps.vorarlberg.at/wahlen/data/LT/LT_2024-10-13.json",
    "vbg_childcare_facilities.csv": "https://data.vorarlberg.gv.at/katalog/bildung/bilkul_vbg_kth_einrichtungen_adressen.csv",
    # the state of Vorarlberg, schools with school code and GKZ, same catalogue
    "vbg_schools.csv": "https://data.vorarlberg.gv.at/katalog/bildung/bilkul_vbg_schulen_adressen.csv",
    # the state of Vorarlberg, population by type of residence, yearly average, same catalogue
    "vbg_residence_type.csv": "https://data.vorarlberg.gv.at/katalog/bevoelkerung/bevges_vbg_bevoelk_ab_1995_geschlecht_wohnsitzqualitaet_jahresdurchschnitt.csv",
    # Statistics Austria, consumer price index 2015, CC BY 4.0
    "vpi15.csv": "https://data.statistik.gv.at/data/OGD_vpi15_VPI_2015_1.csv",
    "vpi10.csv": "https://data.statistik.gv.at/data/OGD_vpi10_VPI_2010_1.csv",
    # Statistics Austria school atlas, CC BY 4.0, every school as a point (EPSG:3857)
    "schulatlas/s_2019_20.json": (
        "https://www.statistik.at/gs-open/ATLAS_SCHULE_OPEN/ows?service=WFS&version=2.0.0&request=GetFeature"
        "&typeNames=ATLAS_SCHULE_OPEN:SCHULEN_2019_20&outputFormat=application/json"
    ),
    "schulatlas/s_2024_25.json": (
        "https://www.statistik.at/gs-open/ATLAS_SCHULE_OPEN/ows?service=WFS&version=2.0.0&request=GetFeature"
        "&typeNames=ATLAS_SCHULE_OPEN:SCHULEN_2024_25&outputFormat=application/json"
    ),
    # statistics office of the state of Styria, primary schools per school year since 1923/24 (only read by hand)
    "styria_statistics/ZR1-Volksschulen-25.pdf": "https://www.landesentwicklung.steiermark.at/cms/dokumente/12651299_141979459/c191e977/ZR1-Volksschulen-25.pdf",
    "styria_statistics/Presseinfo_Bildungsplan_2012.pdf": "https://kommunikation.steiermark.at/cms/dokumente/11697670_29767960/1ee5274d/12_Presseinfo_Bildungsplan_10_01_12.pdf",
    # the state of Styria, OGD "municipal council election results Styria", CC BY 4.0
    "styria_council_elections_ogd.zip": "https://service.stmk.gv.at/ogd/OGD_Data_ABT07/wahlen/GRW_2000-2025_endergebnisse.zip",
    "boundaries_statat_at_2025.geojson": (
        "https://www.statistik.at/gs-open/GEODATA/ows?service=WFS&version=1.0.0"
        "&request=GetFeature&typeName=GEODATA:STATISTIK_AUSTRIA_GEM_20250101"
        "&outputFormat=application/json"
    ),
    "boundaries_statat_at_2011.geojson": (
        "https://www.statistik.at/gs-open/GEODATA/ows?service=WFS&version=1.0.0"
        "&request=GetFeature&typeName=GEODATA:STATISTIK_AUSTRIA_GEM_20110101"
        "&outputFormat=application/json"
    ),
    "vbg_projection.csv": "https://data.vorarlberg.gv.at/katalog/bevoelkerung/bevges_vbg_bevoelkerungsprognose.csv",
    "osm_austria_261119.osm.pbf": "https://download.geofabrik.de/europe/austria/austria-261119.osm.pbf",
    "ikz_study_2016.pdf": (
        "https://www.gemeindeverband.at/system/web/getDocument.ashx?cts=1740867694&fileid=1171998&ncd=1"
    ),
    # Statistics Austria, population by municipality on 1 January 2024, CC BY 4.0
    "bevstand_2024.csv": "https://data.statistik.gv.at/data/OGD_bevstandjbab2002_BevStand_2024.csv",
    # the state of Vorarlberg, overnight stays by municipality and month
    "vbg_overnight_stays.csv": (
        "https://data.vorarlberg.gv.at/katalog/wirtschaft/"
        "wirfin_vbg_tour_ankuenfte_naechtigungen_hauptgliederung_monatlich.csv"
    ),
    # the state of Vorarlberg, municipal finance statistics from 2020 (VRV 2015), via data.gv.at dataset 21dcc58e
    "vbg_result_accounts.csv": (
        "https://data.vorarlberg.gv.at/katalog/wirtschaft/wirfin_vbg_ghd_ergebnishaushalt_vrv2015_ab_2020.csv"
    ),
    "vbg_financing_accounts.csv": (
        "https://data.vorarlberg.gv.at/katalog/wirtschaft/wirfin_vbg_ghd_finanzierungshaushalt_vrv2015_ab_2020.csv"
    ),
    "vbg_asset_accounts.csv": (
        "https://data.vorarlberg.gv.at/katalog/wirtschaft/wirfin_vbg_ghd_vermoegenshaushalt_vrv2015_ab_2020.csv"
    ),
    "vbg_loans.csv": (
        "https://data.vorarlberg.gv.at/katalog/wirtschaft/wirfin_vbg_darlehensendstand_gig_leasing_haftungsendstand.csv"
    ),
    "vbg_population_fag.csv": "https://data.vorarlberg.gv.at/katalog/wirtschaft/wirfin_vbg_ghd_bevoelkerung_fag.csv",
    # BMF, federal grant under §§ 25 and 26 FAG 2024 per municipality (structural fund), as of 13.5.2024
    "bmf_fag26_2024.xlsx": (
        "https://www.bmf.gv.at/dam/jcr:c25ff99a-18fb-4072-83a8-fd103b570c4f/"
        "%C2%A7%C2%A7%2025+26%20FAG%202024%20%C3%9Cberweisung%202024.xlsx"
    ),
    # BMF, same sheet for the transfer of 2026, municipal accounts 2024, as of 10.6.2026
    "bmf_fag26_2026.xlsx": (
        "https://www.bmf.gv.at/dam/jcr:fdf2d6f3-8b99-4ad1-a1f9-94a2f2b759d5/"
        "%C2%A7%C2%A7+25+26+FAG+2024+%C3%9Cberweisung+2026.xlsx"
    ),
    # Statistics Austria, population by municipality and age on 1 January 2020, CC BY 4.0
    "bevstand_2020.csv": "https://data.statistik.gv.at/data/OGD_bevstandjbab2002_BevStand_2020.csv",
    "bevstand_2021.csv": "https://data.statistik.gv.at/data/OGD_bevstandjbab2002_BevStand_2021.csv",
    "bevstand_2022.csv": "https://data.statistik.gv.at/data/OGD_bevstandjbab2002_BevStand_2022.csv",
    "bevstand_2023.csv": "https://data.statistik.gv.at/data/OGD_bevstandjbab2002_BevStand_2023.csv",
    # Austrian Association of Municipalities after BMF, advances on municipal tax shares, table of March 2026
    "tax_share_advances_2026_03.pdf": (
        "https://gemeindebund.at/website2024/wp-content/uploads/2026/03/ertragsanteilvorschusse-marz-2026.pdf"
    ),
    # the state of Vorarlberg (VoGIS), building land by zoning plan, updated daily, CC BY 4.0, EPSG 31254
    "vogis_building_land.csv": "https://vogis.cnv.at/geoserver/ows?service=WFS&version=1.1.0&request=GetFeature&srsName=EPSG:31254&typeName=vogis:siedlung_widmung&outputFormat=csv",
    # Vorarlberg fire brigade association (LFV), annual report 2025, key figures per district
    "lfv_annual_report_2025.pdf": "https://www.lfv-vorarlberg.at/images/stories/Aktuelles/2026/Jahresbericht_2025_klein.pdf",
    # closing accounts 2024 of the eight municipalities that offenerhaushalt.at does not carry, from their own websites
    "municipal_accounts_2024/80106.pdf": "https://www.buers.at/system/web/GetDocument.ashx?cts=1747674559&fileId=1267269",
    "municipal_accounts_2024/80108.pdf": "https://www.dalaas.at/system/web/getDocument.ashx?cts=1751886446&fileid=1275838",
    "municipal_accounts_2024/80113.pdf": "https://gemeinde.lech.at/system/web/GetDocument.ashx?cts=1772734255&fileId=1320570",
    "municipal_accounts_2024/80119.pdf": "https://www.stantonim.at/system/web/GetDocument.ashx?cts=1755857902&fileId=1281624",
    "municipal_accounts_2024/80126.pdf": "https://thueringen.at/site/assets/files/1118/rechnungsabschluss_2024.pdf",
    "municipal_accounts_2024/80208.pdf": "https://www.gemeinde-buch.at/system/web/GetDocument.ashx?cts=1754575775&fileId=1280137",
    "municipal_accounts_2024/80240.pdf": "https://www.wolfurt.at/system/web/getDocument.ashx?cts=1758644813&fileid=1286820",
    "municipal_accounts_2024/80408.pdf": "https://goetzis.at/app/uploads/sites/4/2025/05/RA-2024-Vollversion-digital-Land_signed.pdf",
    # state guidelines on grants to municipalities (Bedarfszuweisungen); the address on vorarlberg.at serves
    # whichever version is current, so the manifest hash records the version read
    "vbg_guideline_grants_current.pdf": "https://vorarlberg.at/documents/302033/472131/Richtlinien+der+Vorarlberger+Landesregierung+f%C3%BCr+die+Gew%C3%A4hrung+von+Bedarfszuweisungen.pdf/a506ced1-b893-d5dc-57b8-2e185aca0a31",
    "vbg_guideline_cooperation_mergers.pdf": "https://vorarlberg.at/documents/302033/472131/Richtlinien+der+Vorarlberger+Landesregierung+f%C3%BCr+die+Gew%C3%A4hrung+von+Bedarfszuweisungen+f%C3%BCr+Gemeindekooperationen+-+Gemeindefusionen.pdf/ddce2a68-3861-f306-7cdd-4f9da1f9ba13",
    "vbg_guideline_grants_2024_12.pdf": "https://www.bmf.gv.at/dam/jcr:ec6f02fb-c059-4c81-967d-6a85ba87d940/Richtlinien%20der%20Vorarlberger%20Landesregierung%20f%C3%BCr%20die%20Gew%C3%A4hrung%20von%20Bedarfszuweisungen_Dezember%202024.pdf",
    "vbg_guideline_grants_2023.pdf": "https://web.archive.org/web/20240318215906id_/https://vorarlberg.at/documents/302033/472131/Richtlinien+der+Vorarlberger+Landesregierung+f%C3%BCr+die+Gew%C3%A4hrung+von+Bedarfszuweisungen.pdf/a506ced1-b893-d5dc-57b8-2e185aca0a31?t=1672667861780",
    "vbg_guideline_grants_2018.pdf": "https://www.bmf.gv.at/dam/jcr:3139afb7-bd49-40de-9111-059fb3518c1c/Vorarlberg_1.pdf",
    # pay of local heads (Ortsvorsteher): municipal ordinances from the legal information system, and the Feldkirch council minutes of the original ordinance
    "feldkirch_salary_ordinance_2025_07.pdf": "https://ogd.ris.bka.gv.at/Dokumente/GemeinderechtAuth/GEMREA_VO_80404_20250704_16/GEMREA_VO_80404_20250704_16.pdf",
    "feldkirch_salary_ordinance_2025_12.pdf": "https://ogd.ris.bka.gv.at/Dokumente/GemeinderechtAuth/GEMREA_VO_80404_20251211_30/GEMREA_VO_80404_20251211_30.pdf",
    "nenzing_salary_ordinance_2025.pdf": "https://ogd.ris.bka.gv.at/Dokumente/GemeinderechtAuth/GEMREA_VO_80116_20250522_2/GEMREA_VO_80116_20250522_2.pdf",
    "bludenz_salary_ordinance_2025.pdf": "https://ogd.ris.bka.gv.at/Dokumente/GemeinderechtAuth/GEMREA_VO_80103_20250520_12/GEMREA_VO_80103_20250520_12.pdf",
    "frastanz_compensation_ordinance_2024.pdf": "https://ogd.ris.bka.gv.at/Dokumente/GemeinderechtAuth/GEMREA_VO_80405_20240129_3/GEMREA_VO_80405_20240129_3.pdf",
    # list of council sessions with dates, for the number of sessions per year
    "frastanz_council_sessions.html": "https://www.frastanz.at/buergerservice/politik/sitzungsprotokolle.html",
    # ordinance on the pay of mayors (LGBl.Nr. 54/2011): § 1 floors and ceilings, § 2 yearly adjustment
    "mayor_pay_ordinance_1.pdf": "https://ogd.ris.bka.gv.at/Dokumente/Landesnormen/LVB40000398/LVB40000398.pdf",
    "mayor_pay_ordinance_2.pdf": "https://ogd.ris.bka.gv.at/Dokumente/Landesnormen/LVB40000399/LVB40000399.pdf",
    # Court of Audit: adjustment factor and base amount I for the pay of officials in states and municipalities, 2024
    "court_of_audit_pay_base_2024.pdf": "https://www.rechnungshof.gv.at/rh/home/home_1/home_6/Kundmachung_Anpassungsfaktor_2024.pdf",
    "feldkirch_council_minutes_2015_12.pdf": "https://www.feldkirch.at/fileadmin/user_upload/document/Stadt/Stadtvertretung/2015_12_15_STV-Protokoll.pdf",
    # federal tax shares 2025 by municipality (Federal Ministry of Finance)
    "bmf_tax_shares_2025.xlsx": "https://www.bmf.gv.at/dam/jcr:1ca87813-95a0-4068-8c10-70a210bfc905/BMF_EA_2025.2026-03-06-12-55-09.xlsx",
    "bmf_tax_shares_2025_brz.xlsx": "https://www.bmf.gv.at/dam/jcr:a60e9a10-c441-4db1-aec8-09f596fae928/BRZ_EA_2025.2026-03-06-12-57-14.xlsx",
    # state budget 2027 with the comparison column 2026 (social fund, grants to municipalities)
    "vbg_state_budget_2027.pdf": "https://suche.vorarlberg.at/VLR/vlr_gov.nsf/0/81F56A0BDA61F89BC1258EB20055F7F0/$FILE/1372026%20Vorlage%20der%20Landesregierung%20Antrag%20auf%20Festlegung%20des%20Voranschlags%202027%20des%20Landes%20Vorarlberg%20und%20des%20Besch%C3%A4ftigungsrahmenplans%20der%20Landesbediensteten%20f%C3%BCr%20das%20Jahr%202027.pdf",
    "brand_closing_accounts_2025.pdf": "https://www.gemeinde-brand.at/system/web/GetDocument.ashx?cts=1780392386&fileId=1337241",
    # travel times: accessibility analysis of the Austrian Conference on Spatial Planning and the model behind it
    "oerok_accessibility_2024.pdf": "https://oerok.gv.at/fileadmin/user_upload/publikationen/Schriftenreihe/216/OEROK_SR216_Erreichbarkeitsanalyse_2024.pdf",
    "accessibility_model_austria_2018.pdf": "https://www.researchstudio.at/wp-content/uploads/2019/08/Castellazzi-prinz-2018.pdf",
    # official vote records of the Styrian council elections, to check the open data files
    "styria_vote_records_2015.xlsx": "https://www.verwaltung.steiermark.at/cms/dokumente/12164421_180951870/b30c19f1/Stimmenprotokoll%20GRW2015_fix.xlsx",
    # timetables for travel by bus and train (transit.py)
    "gtfs/vmobil_gtfs_20260703.zip": "https://mobilitydata.gv.at/sites/default/files/metadataset/sample_data/20260703-0010_gtfs_flex_vmobil_2026.zip",
    "gtfs/oebb_gtfs_2026.zip": "https://static.web.oebb.at/open-data/soll-fahrplan-gtfs/GTFS_Fahrplan_2026.zip",
    # second-home tax: the state's tables of the levy rates (second_homes.py)
    "zag_2026.ods": "https://vorarlberg.at/documents/302033/11576563/ZAG+2026.ods/093f3c22-b866-f12c-b5d0-891972883346?t=1744193782924",
    "zag_2027.ods": "https://vorarlberg.at/documents/302033/11576563/ZAG+2027.ods/8ff4f8ae-b516-b298-6753-cfca9a2be52c?t=1768811347117",
    # answer of the state government to a question in the state parliament on childcare fees (childcare.py)
    "landtag_29_01_322_childcare_2022.pdf": "https://suche.vorarlberg.at/VLR/vlr_gov.nsf/0/E468522DC2BBA32AC125887800506260/$FILE/29.01.322%20Elternbeitr%C3%A4ge,%20%C3%96ffnungstage%20und%20%C3%96ffnungszeiten%20und%20Inanspruchnahme%20von%20Kinderbetreuungseinrichtungen%20und%20Kinderg%C3%A4rten.pdf",
    "styria_vote_records_2020.xlsx": "https://www.verwaltung.steiermark.at/cms/dokumente/12815909_74837281/9523481c/Stimmenprotokoll_28062020_fix.xlsx",
}

# Nextcloud public shares (Environment Agency Austria): the file needs the session cookie and request token of the share page
SHARES = {
    # ÖROK monitoring, building land reserves 2025, CC BY 4.0, GeoPackage in a zip
    "oerok_building_land_2025.zip": ("https://docs.umweltbundesamt.at/s/LiAec6tJ72fjmgA", "Baulandreserven_OGD_2025_v25.zip"),
    "oerok_building_land_2025_info.zip": ("https://docs.umweltbundesamt.at/s/LiAec6tJ72fjmgA", "1_Zusatzinfos.zip"),
}

# list of the out-commuters of one municipality, one request per municipality
COMMUTER_LIST = (
    "https://www.statistik.at/gs-atlas/ATLAS_PENDLER/ows?service=WFS&version=1.0.0"
    "&request=GetFeature&typeName=ATLAS_PENDLER:ATLAS_PENDLER_AUSP_LIST_GEM"
    "&outputFormat=application%2Fjson&viewparams=GKZ:{gkz};DATE:2024-10-31;THRESH_ABS:0"
)

# out-commuters, in-commuters and employed people who work in their own municipality
COMMUTER_INFO = (
    "https://www.statistik.at/gs-atlas/ATLAS_PENDLER/ows?service=WFS&version=1.0.0"
    "&request=GetFeature&typeName=ATLAS_PENDLER:ATLAS_PENDLER_INFO_GEM"
    "&outputFormat=application%2Fjson&viewparams=GKZ:{gkz};DATE:2024-10-31"
)


def get(url: str, tries: int = 5) -> bytes:
    """Download with retries and exponential backoff (Overpass and the WFS answer 502 at times)."""
    for attempt in range(tries):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
                return response.read()
        except (urllib.error.URLError, TimeoutError) as error:
            if attempt == tries - 1:
                raise
            wait = FIRST_WAIT * 2**attempt
            print(f"  {error}, retry in {wait} s")
            time.sleep(wait)
    raise RuntimeError("unreachable")


def get_share(share: str, file: str) -> bytes:
    """Download one file of a Nextcloud public share."""
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    page_request = urllib.request.Request(share, headers={"User-Agent": UA})
    page = opener.open(page_request, timeout=SHARE_PAGE_TIMEOUT).read().decode("utf-8", "replace")
    token = re.search(r'data-requesttoken="([^"]+)"', page).group(1)
    host, key = share.split("/s/")
    headers = {"User-Agent": UA, "requesttoken": token, "X-Requested-With": "XMLHttpRequest"}
    file_request = urllib.request.Request(f"{host}/public.php/dav/files/{key}/{file}", headers=headers)
    return opener.open(file_request, timeout=SHARE_FILE_TIMEOUT).read()


def is_current(manifest: dict, name: str, url: str) -> bool:
    """True if the file is present with the url and checksum recorded in the manifest."""
    path = paths.RAW / name
    recorded = manifest.get(name)
    if not recorded or recorded.get("url") != url or not path.exists():
        return False
    return hashlib.sha256(path.read_bytes()).hexdigest() == recorded["sha256"]


def store(manifest: dict, name: str, url: str, force: bool = False) -> None:
    """Download one source into data/raw unless it is current, and record it in the manifest."""
    if not force and is_current(manifest, name, url):
        print(name, "present, skipped")
        return
    if name in SHARES:
        body = get_share(*SHARES[name])
    else:
        body = get(url)
    path = paths.RAW / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    manifest[name] = {
        "url": url,
        "retrieved": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "bytes": len(body),
        "sha256": hashlib.sha256(body).hexdigest(),
    }
    print(name, len(body))


def store_per_municipality(manifest: dict, prefix: str, url_template: str, force: bool) -> None:
    """One commuter file per municipality of vbg_regional_divisions.csv."""
    with (paths.RAW / "vbg_regional_divisions.csv").open(encoding="utf-8") as file:
        for row in csv.DictReader(file, delimiter=";"):
            municipality_code = row["gkz"]
            store(manifest, f"commuters_2024_raw/{prefix}_{municipality_code}.json", url_template.format(gkz=municipality_code), force)
            time.sleep(COMMUTER_PAUSE)


def main(which: list[str]) -> None:
    """Fetch the named sources, or all of them; "--force" downloads present files again."""
    force = "--force" in which
    which = [name for name in which if name != "--force"]
    manifest_path = paths.RAW / "manifest.json"
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    names = which or list(SOURCES) + list(SHARES) + ["commuters", "commuter_info"]
    for name in names:
        if name == "commuters":
            store_per_municipality(manifest, "ausp", COMMUTER_LIST, force)
        elif name == "commuter_info":
            store_per_municipality(manifest, "info", COMMUTER_INFO, force)
        elif name in SHARES:
            # the manifest records a share as "share url file name"
            store(manifest, name, " ".join(SHARES[name]), force)
        else:
            store(manifest, name, SOURCES[name], force)
        # written after every source, so an interrupted run keeps what it has
        manifest_path.write_text(json.dumps(manifest, indent=1, sort_keys=True))


if __name__ == "__main__":
    main(sys.argv[1:])
