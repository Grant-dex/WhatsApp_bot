"""V4 smoke tests use only ephemeral tenant data and an offline encoder."""
import asyncio
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
sys.path.insert(0,str(ROOT/'tests'))
from test_reliability import ReliabilityTestCase
import database
from admin_api import agent_draft

MODEL = os.environ.get('GAS_TEST_MODEL')


@unittest.skipUnless(MODEL,'Set GAS_TEST_MODEL to the local MiniLM directory')
class CatalogTests(ReliabilityTestCase):
    def setUp(self):
        super().setUp()
        import gas_rag
        self.rag = gas_rag
        self.folder = Path(self.tmp.name)
        self.index = self.folder/'gas_v4.sqlite'
        self.pdf = ROOT/'tests/fixtures/gas_v4/DemoSpec.pdf'
        self.model = Path(MODEL)
        self.assertEqual(gas_rag.build([self.pdf],self.index,self.model),48)

    def ask(self, question):
        return self.rag.answer(question,self.index,self.model)

    def test_ambiguity_and_exact_codes(self):
        for q in ['NG-210X voltage', 'BG-180 NG-210 voltage','NG-210 price and voltage',
                  'NG-210 noise','Biogas continuous 220 kW 60Hz', '天然气 250 千瓦 备用 480 V']:
            r = self.ask(q)
            self.assertEqual((r['action'],r['draft'],r['sources']), ('handoff','',[]),q)
        self.assertIn('480 V',self.ask('NG-210S voltage')['draft'])
        self.assertIn('400 V',self.ask('NG-210 voltage')['draft'])

    def test_transactional_conflict(self):
        original = self.index.read_bytes()
        with self.assertRaisesRegex(ValueError,'Conflicting'):
            self.rag.build([self.pdf,self.pdf],self.index,self.model)
        self.assertEqual(original,self.index.read_bytes())

    def test_excel_parser_with_minimal_ooxml_stream(self):
        # Minimal ZIP fixture exercises the XLSX reader, including skipped blank row.
        path = self.folder/'case.xlsx'
        ns = 'http://schemas.openxmlformats.org/'
        rel = ns+'officeDocument/2006/relationships'
        def links(kind,target):
            return f'<Relationships xmlns="{ns}package/2006/relationships"><Relationship Id="rId1" Type="{rel}/{kind}" Target="{target}"/></Relationships>'
        def row(i, values):
            cells = ''.join(f'<c r="{col}{i}" t="inlineStr"><is><t>{v}</t></is></c>'
                            for col,v in zip('ABCDEFG',values,strict=True))
            return f'<row r="{i}">{cells}</row>'
        xml = ns+'spreadsheetml/2006/main'
        with ZipFile(path,'w') as z:
            z.writestr('[Content_Types].xml',f'<Types xmlns="{ns}package/2006/content-types"><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/></Types>')
            z.writestr('_rels/.rels',links('officeDocument','xl/workbook.xml'))
            z.writestr('xl/workbook.xml',f'<workbook xmlns="{xml}" xmlns:r="{rel}"><sheets><sheet name="SheetA" sheetId="1" r:id="rId1"/></sheets></workbook>')
            z.writestr('xl/_rels/workbook.xml.rels',links('worksheet','worksheets/sheet1.xml'))
            data = row(1,self.rag.FIELDS.values())+row(3,['XT-210','沼气','210 kW','连续','50 Hz','380 V','2780 kg'])
            z.writestr('xl/worksheets/sheet1.xml',f'<worksheet xmlns="{xml}"><sheetData>{data}</sheetData></worksheet>')
        self.assertEqual(self.rag.build([self.pdf,path],self.index,self.model),54)
        r = self.ask('XT-210电压')
        self.assertEqual(r['sources'][0]['title'],'case.xlsx · SheetA!3')
        self.assertIn('380 V',r['draft'])

    def test_reject_missing_units_and_formulas(self):
        for invalid in ['125','=1+1','0 kW','125 kVA']:
            with self.assertRaises(ValueError):
                list(self.rag.sheet_rows([self.rag.FIELDS,['NG-125','Natural gas',invalid,'Continuous','50 Hz','400 V','2010 kg']]))

    def test_preview_route_is_read_only_and_scoped(self):
        cid = self.add_customer('TEST-GAS-V4')
        database.set_customer_ai_pause(cid,datetime.now()+timedelta(hours=1))
        mid = database.save_message(cid,'inbound','NG-210S voltage?',status='received',message_type='text')
        with patch.dict(os.environ,WHATSAPP_GAS_V4_MODEL=MODEL), patch('presales_agent._step') as remote:
            with patch('presales_agent.get_data_dir',return_value=self.folder):
                reply = json.loads(asyncio.run(agent_draft(cid,mid)).body)
                self.assertEqual(reply['tools'],['gas_rag_v4'])
                self.assertIn('480 V',reply['draft'])
                self.assertIn('p.3',reply['sources'][0]['title'])
                self.assertFalse(self.outbound_rows(cid))
                remote.assert_not_called()
            with patch('presales_agent.get_data_dir',return_value=self.folder/'other'):
                reply = json.loads(asyncio.run(agent_draft(cid,mid)).body)
                remote.assert_not_called()
                self.assertFalse(reply['sources'])
                self.assertFalse(reply['draft'])
