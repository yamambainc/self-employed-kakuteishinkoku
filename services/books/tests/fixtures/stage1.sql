BEGIN TRANSACTION;
CREATE TABLE account (
	code TEXT NOT NULL, 
	name TEXT NOT NULL, 
	category TEXT NOT NULL, 
	report_line TEXT NOT NULL, 
	default_tax_category TEXT, 
	system_role TEXT, 
	is_active INTEGER NOT NULL, 
	sort_order INTEGER NOT NULL, 
	CONSTRAINT pk_account PRIMARY KEY (code), 
	CONSTRAINT ck_account_category_is_known CHECK (category IN ('ASSET', 'LIABILITY', 'EQUITY', 'REVENUE', 'EXPENSE')), 
	CONSTRAINT ck_account_is_active_is_flag CHECK (is_active IN (0, 1)), 
	CONSTRAINT fk_account_default_tax_category FOREIGN KEY(default_tax_category) REFERENCES tax_category (code), 
	CONSTRAINT uq_account_name UNIQUE (name), 
	CONSTRAINT uq_account_system_role UNIQUE (system_role)
)
 STRICT

;
INSERT INTO "account" VALUES('cash','現金','ASSET','CASH',NULL,NULL,1,10);
INSERT INTO "account" VALUES('checking_deposit','当座預金','ASSET','CHECKING_DEPOSIT',NULL,NULL,1,20);
INSERT INTO "account" VALUES('time_deposit','定期預金','ASSET','TIME_DEPOSIT',NULL,NULL,1,30);
INSERT INTO "account" VALUES('ordinary_deposit','普通預金','ASSET','OTHER_DEPOSIT',NULL,NULL,1,40);
INSERT INTO "account" VALUES('notes_receivable','受取手形','ASSET','NOTES_RECEIVABLE',NULL,NULL,1,50);
INSERT INTO "account" VALUES('accounts_receivable','売掛金','ASSET','ACCOUNTS_RECEIVABLE',NULL,'RECEIVABLE',1,60);
INSERT INTO "account" VALUES('securities','有価証券','ASSET','SECURITIES',NULL,NULL,1,70);
INSERT INTO "account" VALUES('inventory','棚卸資産','ASSET','INVENTORY',NULL,NULL,1,80);
INSERT INTO "account" VALUES('prepayments','前払金','ASSET','PREPAYMENTS',NULL,NULL,1,90);
INSERT INTO "account" VALUES('loans_receivable','貸付金','ASSET','LOANS_RECEIVABLE',NULL,NULL,1,100);
INSERT INTO "account" VALUES('buildings','建物','ASSET','BUILDINGS','purchase_taxable_standard',NULL,1,110);
INSERT INTO "account" VALUES('building_equipment','建物附属設備','ASSET','BUILDING_EQUIPMENT','purchase_taxable_standard',NULL,1,120);
INSERT INTO "account" VALUES('machinery','機械装置','ASSET','MACHINERY','purchase_taxable_standard',NULL,1,130);
INSERT INTO "account" VALUES('vehicles','車両運搬具','ASSET','VEHICLES','purchase_taxable_standard',NULL,1,140);
INSERT INTO "account" VALUES('tools','工具器具備品','ASSET','TOOLS','purchase_taxable_standard',NULL,1,150);
INSERT INTO "account" VALUES('land','土地','ASSET','LAND','purchase_exempt',NULL,1,160);
INSERT INTO "account" VALUES('prepaid_expenses','前払費用','ASSET','ASSET_EXTRA',NULL,NULL,1,170);
INSERT INTO "account" VALUES('startup_costs','開業費','ASSET','ASSET_EXTRA','purchase_taxable_standard',NULL,1,180);
INSERT INTO "account" VALUES('transfer_clearing','資金移動中','ASSET','ASSET_EXTRA',NULL,'TRANSFER_CLEARING',1,190);
INSERT INTO "account" VALUES('input_tax','仮払消費税','ASSET','ASSET_EXTRA',NULL,'INPUT_TAX',1,200);
INSERT INTO "account" VALUES('interim_tax_asset','仮払金（消費税の中間納付）','ASSET','ASSET_EXTRA',NULL,'INTERIM_TAX_ASSET',1,210);
INSERT INTO "account" VALUES('notes_payable','支払手形','LIABILITY','NOTES_PAYABLE',NULL,NULL,1,220);
INSERT INTO "account" VALUES('accounts_payable','買掛金','LIABILITY','ACCOUNTS_PAYABLE',NULL,NULL,1,230);
INSERT INTO "account" VALUES('borrowings','借入金','LIABILITY','BORROWINGS',NULL,NULL,1,240);
INSERT INTO "account" VALUES('accrued_liabilities','未払金','LIABILITY','ACCRUED_LIABILITIES',NULL,NULL,1,250);
INSERT INTO "account" VALUES('advances_received','前受金','LIABILITY','ADVANCES_RECEIVED',NULL,NULL,1,260);
INSERT INTO "account" VALUES('deposits_received','預り金','LIABILITY','DEPOSITS_RECEIVED',NULL,NULL,1,270);
INSERT INTO "account" VALUES('bad_debt_allowance','貸倒引当金','LIABILITY','BAD_DEBT_ALLOWANCE',NULL,NULL,1,280);
INSERT INTO "account" VALUES('output_tax','仮受消費税','LIABILITY','LIABILITY_EXTRA',NULL,'OUTPUT_TAX',1,290);
INSERT INTO "account" VALUES('tax_payable','未払消費税','LIABILITY','LIABILITY_EXTRA',NULL,'TAX_PAYABLE',1,300);
INSERT INTO "account" VALUES('owner_draw','事業主貸','EQUITY','OWNER_DRAW',NULL,'OWNER_DRAW',1,310);
INSERT INTO "account" VALUES('owner_draw_withholding','事業主貸（源泉所得税）','EQUITY','OWNER_DRAW',NULL,'OWNER_DRAW_WITHHOLDING',1,320);
INSERT INTO "account" VALUES('owner_contribution','事業主借','EQUITY','OWNER_CONTRIBUTION',NULL,'OWNER_CONTRIBUTION',1,330);
INSERT INTO "account" VALUES('capital','元入金','EQUITY','CAPITAL',NULL,'CAPITAL',1,340);
INSERT INTO "account" VALUES('sales','売上高','REVENUE','SALES','sale_taxable_standard',NULL,1,350);
INSERT INTO "account" VALUES('home_consumption','家事消費','REVENUE','HOME_CONSUMPTION','sale_taxable_standard',NULL,1,360);
INSERT INTO "account" VALUES('other_income','雑収入','REVENUE','OTHER_INCOME','sale_taxable_standard',NULL,1,370);
INSERT INTO "account" VALUES('bad_debt_allowance_reversal','貸倒引当金戻入','REVENUE','BAD_DEBT_ALLOWANCE_REVERSAL','sale_out_of_scope',NULL,1,380);
INSERT INTO "account" VALUES('opening_inventory','期首商品棚卸高','EXPENSE','OPENING_INVENTORY','purchase_out_of_scope',NULL,1,390);
INSERT INTO "account" VALUES('purchases','仕入高','EXPENSE','PURCHASES','purchase_taxable_standard',NULL,1,400);
INSERT INTO "account" VALUES('closing_inventory','期末商品棚卸高','EXPENSE','CLOSING_INVENTORY','purchase_out_of_scope',NULL,1,410);
INSERT INTO "account" VALUES('taxes_and_dues','租税公課','EXPENSE','TAXES_AND_DUES','purchase_out_of_scope',NULL,1,420);
INSERT INTO "account" VALUES('interim_tax_expense','租税公課（消費税の中間納付）','EXPENSE','TAXES_AND_DUES','purchase_out_of_scope','INTERIM_TAX_EXPENSE',1,430);
INSERT INTO "account" VALUES('packing_and_freight','荷造運賃','EXPENSE','PACKING_AND_FREIGHT','purchase_taxable_standard',NULL,1,440);
INSERT INTO "account" VALUES('utilities','水道光熱費','EXPENSE','UTILITIES','purchase_taxable_standard',NULL,1,450);
INSERT INTO "account" VALUES('travel','旅費交通費','EXPENSE','TRAVEL','purchase_taxable_standard',NULL,1,460);
INSERT INTO "account" VALUES('communication','通信費','EXPENSE','COMMUNICATION','purchase_taxable_standard',NULL,1,470);
INSERT INTO "account" VALUES('advertising','広告宣伝費','EXPENSE','ADVERTISING','purchase_taxable_standard',NULL,1,480);
INSERT INTO "account" VALUES('entertainment','接待交際費','EXPENSE','ENTERTAINMENT','purchase_taxable_standard',NULL,1,490);
INSERT INTO "account" VALUES('insurance','損害保険料','EXPENSE','INSURANCE','purchase_exempt',NULL,1,500);
INSERT INTO "account" VALUES('repairs','修繕費','EXPENSE','REPAIRS','purchase_taxable_standard',NULL,1,510);
INSERT INTO "account" VALUES('supplies','消耗品費','EXPENSE','SUPPLIES','purchase_taxable_standard',NULL,1,520);
INSERT INTO "account" VALUES('depreciation','減価償却費','EXPENSE','DEPRECIATION','purchase_out_of_scope','DEPRECIATION',1,530);
INSERT INTO "account" VALUES('welfare','福利厚生費','EXPENSE','WELFARE','purchase_taxable_standard',NULL,1,540);
INSERT INTO "account" VALUES('wages','給料賃金','EXPENSE','WAGES','purchase_out_of_scope',NULL,1,550);
INSERT INTO "account" VALUES('outsourcing','外注工賃','EXPENSE','OUTSOURCING','purchase_taxable_standard',NULL,1,560);
INSERT INTO "account" VALUES('interest','利子割引料','EXPENSE','INTEREST','purchase_exempt',NULL,1,570);
INSERT INTO "account" VALUES('rent','地代家賃','EXPENSE','RENT',NULL,NULL,1,580);
INSERT INTO "account" VALUES('bad_debts','貸倒金','EXPENSE','BAD_DEBTS','purchase_out_of_scope',NULL,1,590);
INSERT INTO "account" VALUES('books','新聞図書費','EXPENSE','EXPENSE_EXTRA','purchase_taxable_standard',NULL,1,600);
INSERT INTO "account" VALUES('fees','支払手数料','EXPENSE','EXPENSE_EXTRA','purchase_taxable_standard',NULL,1,610);
INSERT INTO "account" VALUES('miscellaneous','雑費','EXPENSE','MISCELLANEOUS','purchase_taxable_standard',NULL,1,620);
INSERT INTO "account" VALUES('allowance_individual','貸倒引当金繰入（個別評価）','EXPENSE','BAD_DEBT_ALLOWANCE_INDIVIDUAL','purchase_out_of_scope',NULL,1,630);
INSERT INTO "account" VALUES('allowance_collective','貸倒引当金繰入（一括評価）','EXPENSE','BAD_DEBT_ALLOWANCE_COLLECTIVE','purchase_out_of_scope',NULL,1,640);
INSERT INTO "account" VALUES('family_employee_salaries','専従者給与','EXPENSE','FAMILY_EMPLOYEE_SALARIES','purchase_out_of_scope',NULL,1,650);
CREATE TABLE alembic_version (
	version_num VARCHAR(32) NOT NULL, 
	CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num)
);
INSERT INTO "alembic_version" VALUES('0001');
CREATE TABLE audit_log (
	id TEXT NOT NULL, 
	table_name TEXT NOT NULL, 
	row_id TEXT NOT NULL, 
	action TEXT NOT NULL, 
	before_json TEXT, 
	after_json TEXT, 
	actor TEXT NOT NULL, 
	occurred_at TEXT NOT NULL, 
	CONSTRAINT pk_audit_log PRIMARY KEY (id), 
	CONSTRAINT ck_audit_log_action_is_known CHECK (action IN ('CREATE', 'UPDATE', 'VOID'))
)
 STRICT

;
INSERT INTO "audit_log" VALUES('01a2b651-3160-74f1-916b-7019f3f29cde','partner','01a2b651-315a-7634-a5ae-1d052737c3ee','CREATE',NULL,'{"address": null, "aliases": ["カクウシヨウジ"], "corporate_number": null, "default_account_code": null, "invoice_registrations": [{"registration_no": "T1234567890123", "valid_from": "2023-10-01", "valid_to": "9999-12-31"}], "name": "架空商事", "name_kana": null}','ui','2026-12-27T07:05:04.096695Z');
INSERT INTO "audit_log" VALUES('01a2b651-3198-7483-a643-a33a00860bdd','import_source','01a2b651-3196-77b8-9156-d3ffc1dc823a','CREATE',NULL,'{"account_label": "999", "booking_started_on": "2026-01-01", "closed_on": null, "external_account_hash": "1f433cf412360e8ab1a36f8d83f1cb32a51419833e07004f9ca962a888d12e00", "ledger_account_code": "ordinary_deposit", "name": "事業用口座", "nature": "LEDGER", "opened_on": null, "parent_source_id": null}','ui','2026-12-27T07:05:04.152314Z');
INSERT INTO "audit_log" VALUES('01a2b651-322e-7692-9bb9-32b4888fa232','import_source','01a2b651-322d-7645-9080-db94689093a5','CREATE',NULL,'{"account_label": "999", "booking_started_on": "2026-01-01", "closed_on": null, "external_account_hash": "34dff4c6f5eecf1238b2da7133e27d0c32f8b88c41a7e4f51167cff7239f0508", "ledger_account_code": "time_deposit", "name": "積立口座", "nature": "LEDGER", "opened_on": null, "parent_source_id": null}','ui','2026-12-27T07:05:04.302123Z');
INSERT INTO "audit_log" VALUES('01a2b651-343d-74d6-80bc-cd9b7acc4c1f','transaction','01a2b651-3248-7390-a9e8-15193911eb8c','UPDATE',NULL,'{"merged_into_id": "01a2b651-31f9-749f-8bf9-ac1efad7aa2c"}','ui','2026-12-27T07:05:04.829891Z');
INSERT INTO "audit_log" VALUES('01a2b651-34b2-75e6-8bab-392bb4c68757','posting_rule','01a2b651-34af-7512-98f3-119852c3752b','CREATE',NULL,'{"account_code": "utilities", "auto_post": 1, "counterparty_pattern": "カクウデンリヨク", "description": null, "direction": "OUT", "is_active": 1, "kind_code": null, "max_amount": null, "min_amount": null, "name": "電気代", "partner_id": null, "priority": 10, "source_id": null, "tax_category_code": null}','ui','2026-12-27T07:05:04.946456Z');
CREATE TABLE document (
	id TEXT NOT NULL, 
	kind TEXT NOT NULL, 
	received_as TEXT NOT NULL, 
	object_key TEXT NOT NULL, 
	sha256 TEXT NOT NULL, 
	file_name TEXT NOT NULL, 
	media_type TEXT NOT NULL, 
	byte_size INTEGER NOT NULL, 
	transaction_date TEXT, 
	amount INTEGER, 
	counterparty TEXT, 
	created_at TEXT NOT NULL, 
	actor TEXT NOT NULL, 
	voided_at TEXT, 
	void_reason TEXT, 
	CONSTRAINT pk_document PRIMARY KEY (id), 
	CONSTRAINT ck_document_kind_is_known CHECK (kind IN ('RECEIPT', 'INVOICE_ISSUED', 'INVOICE_RECEIVED', 'IMPORT_FILE', 'CERTIFICATE', 'GENERATED', 'OTHER')), 
	CONSTRAINT ck_document_is_searchable CHECK (kind NOT IN ('RECEIPT', 'INVOICE_ISSUED', 'INVOICE_RECEIVED') OR (transaction_date IS NOT NULL AND amount IS NOT NULL AND counterparty IS NOT NULL)), 
	CONSTRAINT ck_document_received_as_is_known CHECK (received_as IN ('ELECTRONIC', 'PAPER_COPY')), 
	CONSTRAINT ck_document_void_has_reason CHECK ((voided_at IS NULL) = (void_reason IS NULL)), 
	CONSTRAINT ck_document_amount_is_not_negative CHECK (amount IS NULL OR amount >= 0), 
	CONSTRAINT ck_document_has_content CHECK (byte_size > 0), 
	CONSTRAINT ck_document_sha256_length CHECK (length(sha256) = 64), 
	CONSTRAINT ck_document_transaction_date_is_date CHECK (transaction_date IS NULL OR date(transaction_date) IS transaction_date), 
	CONSTRAINT fk_document_counterparty FOREIGN KEY(counterparty) REFERENCES partner (id)
)
 STRICT

;
INSERT INTO "document" VALUES('01a2b651-31f0-769b-9d3c-b88b689af32d','IMPORT_FILE','ELECTRONIC','documents/71/717f0c96b664c669d709f2dd57d7f15eb53b8e3bb9352dd568463b7d34faeeea','717f0c96b664c669d709f2dd57d7f15eb53b8e3bb9352dd568463b7d34faeeea','statement.csv','text/csv',813,NULL,NULL,NULL,'2026-12-27T07:05:04.240068Z','ui',NULL,NULL);
INSERT INTO "document" VALUES('01a2b651-3246-7319-b921-07946c80a5d1','IMPORT_FILE','ELECTRONIC','documents/fa/fa259a3733b35c24fcefb938980439d67a6d29929c401afab63c8c5b5230f6e9','fa259a3733b35c24fcefb938980439d67a6d29929c401afab63c8c5b5230f6e9','statement.csv','text/csv',277,NULL,NULL,NULL,'2026-12-27T07:05:04.326471Z','ui',NULL,NULL);
INSERT INTO "document" VALUES('01a2b651-327c-7440-9ce2-76f55d2ee06b','IMPORT_FILE','ELECTRONIC','documents/87/87bee6f90a10e27344d99aedc1b4c5b1b92d3eeac8d2305210e959c4a6880ab5','87bee6f90a10e27344d99aedc1b4c5b1b92d3eeac8d2305210e959c4a6880ab5','statement.csv','text/csv',1186,NULL,NULL,NULL,'2026-12-27T07:05:04.380278Z','ui',NULL,NULL);
INSERT INTO "document" VALUES('01a2b651-333a-7486-9548-be4608a90c18','RECEIPT','ELECTRONIC','documents/08/085207f00ab4089b386a5eff743743e00cb3c275073fba140f09b4ef8e1a60a7','085207f00ab4089b386a5eff743743e00cb3c275073fba140f09b4ef8e1a60a7','receipt.pdf','application/pdf',18,'2026-04-10',5500,'01a2b651-315a-7634-a5ae-1d052737c3ee','2026-12-27T07:05:04.570654Z','ui',NULL,NULL);
CREATE TABLE document_link (
	id TEXT NOT NULL, 
	document_id TEXT NOT NULL, 
	journal_entry_id TEXT, 
	linked_at TEXT NOT NULL, 
	linked_by TEXT NOT NULL, 
	unlinked_at TEXT, 
	unlinked_by TEXT, 
	CONSTRAINT pk_document_link PRIMARY KEY (id), 
	CONSTRAINT ck_document_link_has_one_target CHECK ((journal_entry_id IS NOT NULL) = 1), 
	CONSTRAINT ck_document_link_unlink_has_actor CHECK ((unlinked_at IS NULL) = (unlinked_by IS NULL)), 
	CONSTRAINT fk_document_link_document_id FOREIGN KEY(document_id) REFERENCES document (id), 
	CONSTRAINT fk_document_link_journal_entry_id FOREIGN KEY(journal_entry_id) REFERENCES journal_entry (id)
)
 STRICT

;
INSERT INTO "document_link" VALUES('01a2b651-3355-74b5-90d0-5076c61cd299','01a2b651-333a-7486-9548-be4608a90c18','01a2b651-32f5-76cd-b494-971bf6f6f17d','2026-12-27T07:05:04.597660Z','ui',NULL,NULL);
INSERT INTO "document_link" VALUES('01a2b651-3390-7725-b01c-1c123186eba3','01a2b651-333a-7486-9548-be4608a90c18','01a2b651-338b-7389-b4cc-f6422f6a7dc8','2026-12-27T07:05:04.656795Z','ui',NULL,NULL);
CREATE TABLE fiscal_year (
	year INTEGER NOT NULL, 
	state TEXT NOT NULL, 
	book_start_date TEXT NOT NULL, 
	is_opening_year INTEGER NOT NULL, 
	closed_business_on TEXT, 
	CONSTRAINT pk_fiscal_year PRIMARY KEY (year), 
	CONSTRAINT ck_fiscal_year_state_is_known CHECK (state IN ('OPEN', 'CLOSED')), 
	CONSTRAINT ck_fiscal_year_book_start_date_is_date CHECK (book_start_date IS NULL OR date(book_start_date) IS book_start_date), 
	CONSTRAINT ck_fiscal_year_closed_business_on_is_date CHECK (closed_business_on IS NULL OR date(closed_business_on) IS closed_business_on), 
	CONSTRAINT ck_fiscal_year_is_opening_year_is_flag CHECK (is_opening_year IN (0, 1)), 
	CONSTRAINT ck_fiscal_year_starts_in_year CHECK (substr(book_start_date, 1, 4) = CAST(year AS TEXT))
)
 STRICT

;
INSERT INTO "fiscal_year" VALUES(2026,'OPEN','2026-01-01',0,NULL);
CREATE TABLE fiscal_year_event (
	id TEXT NOT NULL, 
	year INTEGER NOT NULL, 
	kind TEXT NOT NULL, 
	reason TEXT, 
	actor TEXT NOT NULL, 
	occurred_at TEXT NOT NULL, 
	CONSTRAINT pk_fiscal_year_event PRIMARY KEY (id), 
	CONSTRAINT ck_fiscal_year_event_reopen_has_reason CHECK (kind = 'CLOSE' OR reason IS NOT NULL), 
	CONSTRAINT ck_fiscal_year_event_kind_is_known CHECK (kind IN ('CLOSE', 'REOPEN')), 
	CONSTRAINT fk_fiscal_year_event_year FOREIGN KEY(year) REFERENCES fiscal_year (year)
)
 STRICT

;
CREATE TABLE fiscal_year_setting (
	year INTEGER NOT NULL, 
	return_type TEXT NOT NULL, 
	consumption_tax_method TEXT NOT NULL, 
	consumption_tax_special_code TEXT, 
	taxable_from TEXT, 
	base_period_sales_amount INTEGER, 
	specified_period_sales_amount INTEGER, 
	interim_national_amount INTEGER, 
	interim_local_amount INTEGER, 
	simplified_category TEXT, 
	tax_accounting TEXT NOT NULL, 
	invoice_registration_no TEXT, 
	invoice_registered_on TEXT, 
	CONSTRAINT pk_fiscal_year_setting PRIMARY KEY (year), 
	CONSTRAINT ck_fiscal_year_setting_exempt_is_tax_included CHECK (consumption_tax_method <> 'EXEMPT' OR tax_accounting = 'INCLUDED'), 
	CONSTRAINT ck_fiscal_year_setting_taxable_has_start CHECK (consumption_tax_method = 'EXEMPT' OR taxable_from IS NOT NULL), 
	CONSTRAINT ck_fiscal_year_setting_consumption_tax_method_is_known CHECK (consumption_tax_method IN ('EXEMPT', 'SIMPLIFIED', 'STANDARD')), 
	CONSTRAINT ck_fiscal_year_setting_return_type_is_known CHECK (return_type IN ('BLUE', 'WHITE')), 
	CONSTRAINT ck_fiscal_year_setting_tax_accounting_is_known CHECK (tax_accounting IN ('INCLUDED', 'EXCLUDED')), 
	CONSTRAINT ck_fiscal_year_setting_invoice_registered_on_is_date CHECK (invoice_registered_on IS NULL OR date(invoice_registered_on) IS invoice_registered_on), 
	CONSTRAINT ck_fiscal_year_setting_taxable_from_is_date CHECK (taxable_from IS NULL OR date(taxable_from) IS taxable_from), 
	CONSTRAINT fk_fiscal_year_setting_year FOREIGN KEY(year) REFERENCES fiscal_year (year)
)
 STRICT

;
INSERT INTO "fiscal_year_setting" VALUES(2026,'BLUE','EXEMPT',NULL,NULL,NULL,NULL,NULL,NULL,NULL,'INCLUDED',NULL,NULL);
CREATE TABLE idempotency_key (
	"key" TEXT NOT NULL, 
	fingerprint TEXT NOT NULL, 
	status INTEGER NOT NULL, 
	response_json TEXT NOT NULL, 
	created_at TEXT NOT NULL, 
	CONSTRAINT pk_idempotency_key PRIMARY KEY ("key")
)
 STRICT

;
INSERT INTO "idempotency_key" VALUES('test-key-0','054a2d79844175d44cccc60be4c42679bff96904051948e32c1fc69477a1049a',201,'{"year":2026,"state":"OPEN","book_start_date":"2026-01-01","is_opening_year":false,"closed_business_on":null,"is_first":true,"settings":{"return_type":"BLUE","consumption_tax_method":"EXEMPT","consumption_tax_special_code":null,"taxable_from":null,"base_period_sales_amount":null,"specified_period_sales_amount":null,"interim_national_amount":null,"interim_local_amount":null,"simplified_category":null,"tax_accounting":"INCLUDED","invoice_registration_no":null,"invoice_registered_on":null}}','2026-12-27T07:05:04.028595Z');
INSERT INTO "idempotency_key" VALUES('test-key-1','04c27d32068c012b947acc0eb72646a45e06d83caba6106fd71f780996a6913f',201,'{"name":"架空商事","name_kana":null,"address":null,"corporate_number":null,"default_account_code":null,"aliases":["カクウシヨウジ"],"invoice_registrations":[{"registration_no":"T1234567890123","valid_from":"2023-10-01","valid_to":"9999-12-31"}],"id":"01a2b651-315a-7634-a5ae-1d052737c3ee","is_active":true}','2026-12-27T07:05:04.100410Z');
INSERT INTO "idempotency_key" VALUES('test-key-3','7b57f020f5dd8fdbbf16a568480158659fe204e8960dc2044126fb572c8ea90a',201,'{"id":"01a2b651-3196-77b8-9156-d3ffc1dc823a","name":"事業用口座","nature":"LEDGER","ledger_account_code":"ordinary_deposit","ledger_account_name":"普通預金","parent_source_id":null,"booking_started_on":"2026-01-01","opened_on":null,"closed_on":null,"account_label":"999","has_imports":false,"before_booking_count":0,"unbooked_count":0,"missing_periods":[]}','2026-12-27T07:05:04.159421Z');
INSERT INTO "idempotency_key" VALUES('test-key-4','200eaa7db44dbfd4df4d3fa936412722ee7fa420c59987c601a5e7ebc15d0cfe',201,'{"import_id":"01a2b651-31f1-74ba-a6fc-8086ec6cdfaf","format":"gmo_aozora_zengin_csv","format_name":"GMO あおぞらネット銀行 全銀協形式","source_id":"01a2b651-3196-77b8-9156-d3ffc1dc823a","source_name":"事業用口座","period":{"from":"2026-04-01","to":"2026-04-30"},"checks":["BALANCE","COUNT","TOTAL"],"new_count":7,"duplicate_count":0,"auto_posted_count":0,"before_booking_count":0,"missing_periods":[]}','2026-12-27T07:05:04.284076Z');
INSERT INTO "idempotency_key" VALUES('test-key-6','74860ddb22a1962da41bcfb457cb6a15575cfbb5bdb34eb84b3cfb7c99781f41',201,'{"id":"01a2b651-322d-7645-9080-db94689093a5","name":"積立口座","nature":"LEDGER","ledger_account_code":"time_deposit","ledger_account_name":"定期預金","parent_source_id":null,"booking_started_on":"2026-01-01","opened_on":null,"closed_on":null,"account_label":"999","has_imports":false,"before_booking_count":0,"unbooked_count":0,"missing_periods":[]}','2026-12-27T07:05:04.307010Z');
INSERT INTO "idempotency_key" VALUES('test-key-7','ae2a1dd4cc5bc4153e39be20d5dafb73d5c3d2de10463d5d491e72f8b6cf22b8',201,'{"import_id":"01a2b651-3247-726b-9da8-13ae5c2735de","format":"gmo_aozora_zengin_csv","format_name":"GMO あおぞらネット銀行 全銀協形式","source_id":"01a2b651-322d-7645-9080-db94689093a5","source_name":"積立口座","period":{"from":"2026-04-01","to":"2026-04-30"},"checks":["BALANCE","COUNT","TOTAL"],"new_count":1,"duplicate_count":0,"auto_posted_count":0,"before_booking_count":0,"missing_periods":[]}','2026-12-27T07:05:04.333074Z');
INSERT INTO "idempotency_key" VALUES('test-key-8','31cd28eae51c2db92a3ec13b9e39ac10c5c56dae1e759a974eded2dec1f674a8',201,'{"import_id":"01a2b651-327d-700e-be2c-8352875a329b","format":"gmo_aozora_zengin_csv","format_name":"GMO あおぞらネット銀行 全銀協形式","source_id":"01a2b651-3196-77b8-9156-d3ffc1dc823a","source_name":"事業用口座","period":{"from":"2026-04-01","to":"2026-05-31"},"checks":["BALANCE","COUNT","TOTAL"],"new_count":4,"duplicate_count":7,"auto_posted_count":0,"before_booking_count":0,"missing_periods":[]}','2026-12-27T07:05:04.413418Z');
INSERT INTO "idempotency_key" VALUES('test-key-9','ce102b0839d43acf297f59b578470be90a5ec85d09377aacdc51ae451d441787',201,'{"transaction":{"id":"01a2b651-31f2-72be-aeb4-35013c13037d","line_date":"2026-04-10","direction":"OUT","amount":5500,"counterparty":null,"description":null,"status":"posted","entry":{"id":"01a2b651-32f5-76cd-b494-971bf6f6f17d","entry_no":2},"entry_accounts":["消耗品費"],"ledger_lines":[{"id":"01a2b651-31f1-74ba-a6fc-8087823c385d","source_id":"01a2b651-3196-77b8-9156-d3ffc1dc823a","source_name":"事業用口座","account_code":"ordinary_deposit","account_name":"普通預金","line_date":"2026-04-10","direction":"OUT","amount":5500,"kind_code":"OTHER","counterparty":null,"description":null}],"detail_lines":[],"is_merged":false},"entry":{"id":"01a2b651-32f5-76cd-b494-971bf6f6f17d","year":2026,"entry_no":2,"entry_date":"2026-04-10","kind":"NORMAL","description":"架空の仕訳","amount":5500,"lines":[{"id":"01a2b651-32f6-76ac-bb4d-73a3c3485df6","line_no":1,"side":"DEBIT","account_code":"supplies","account_name":"消耗品費","amount":5500,"partner_id":null,"partner_name":null,"tax_category_code":"purchase_taxable_standard","tax_category_name":"課税仕入 標準税率","tax_date":"2026-04-10","tax_amount":500,"invoice_status":"TRANSITIONAL","memo":null},{"id":"01a2b651-32f8-76cb-9e83-480a53c01a13","line_no":2,"side":"CREDIT","account_code":"ordinary_deposit","account_name":"普通預金","amount":5500,"partner_id":null,"partner_name":null,"tax_category_code":null,"tax_category_name":null,"tax_date":null,"tax_amount":null,"invoice_status":null,"memo":null}],"reason":null,"actor":"ui","posted_at":"2026-12-27T07:05:04.506290Z","reverses":null,"reversed_by":null,"corrects":null,"corrected_by":null,"documents":[],"transactions":[{"id":"01a2b651-31f2-72be-aeb4-35013c13037d","source_name":"事業用口座","line_date":"2026-04-10","signed_amount":-5500}],"is_changeable":true}}','2026-12-27T07:05:04.519519Z');
INSERT INTO "idempotency_key" VALUES('test-key-10','a3a08f57276b57ca72fe46c5fdcceaa65909513558c05083c81d25b00fe6109d',201,'{"id":"01a2b651-333a-7486-9548-be4608a90c18","kind":"RECEIPT","received_as":"ELECTRONIC","file_name":"receipt.pdf","media_type":"application/pdf","byte_size":18,"transaction_date":"2026-04-10","amount":5500,"partner_id":"01a2b651-315a-7634-a5ae-1d052737c3ee","partner_name":"架空商事","created_at":"2026-12-27T07:05:04.570654Z","voided_at":null,"void_reason":null,"can_preview":true,"has_same_file":false,"links":[]}','2026-12-27T07:05:04.576003Z');
INSERT INTO "idempotency_key" VALUES('test-key-11','0318e231d561fe463b1b1dabf2f9565fbe2e5c5b45139b41e7bc820b9e2ec43d',201,'{"id":"01a2b651-333a-7486-9548-be4608a90c18","kind":"RECEIPT","received_as":"ELECTRONIC","file_name":"receipt.pdf","media_type":"application/pdf","byte_size":18,"transaction_date":"2026-04-10","amount":5500,"partner_id":"01a2b651-315a-7634-a5ae-1d052737c3ee","partner_name":"架空商事","created_at":"2026-12-27T07:05:04.570654Z","voided_at":null,"void_reason":null,"can_preview":true,"has_same_file":false,"links":[{"id":"01a2b651-3355-74b5-90d0-5076c61cd299","entry":{"id":"01a2b651-32f5-76cd-b494-971bf6f6f17d","entry_no":2},"entry_date":"2026-04-10","description":"架空の仕訳"}]}','2026-12-27T07:05:04.602231Z');
INSERT INTO "idempotency_key" VALUES('test-key-12','1ef7d45c93fbe7df34b7aa7f0070c8d9959925853183e962c052022e3c4bcff9',201,'{"reversal":{"id":"01a2b651-337b-75bb-a702-2413bc34dd7c","year":2026,"entry_no":3,"entry_date":"2026-04-10","kind":"REVERSAL","description":"架空の仕訳","amount":5500,"lines":[{"id":"01a2b651-337d-72af-9698-5eb91315e2b2","line_no":1,"side":"CREDIT","account_code":"supplies","account_name":"消耗品費","amount":5500,"partner_id":null,"partner_name":null,"tax_category_code":"purchase_taxable_standard","tax_category_name":"課税仕入 標準税率","tax_date":"2026-04-10","tax_amount":500,"invoice_status":"TRANSITIONAL","memo":null},{"id":"01a2b651-3380-70aa-aa5c-603bfa2db863","line_no":2,"side":"DEBIT","account_code":"ordinary_deposit","account_name":"普通預金","amount":5500,"partner_id":null,"partner_name":null,"tax_category_code":null,"tax_category_name":null,"tax_date":null,"tax_amount":null,"invoice_status":null,"memo":null}],"reason":"科目の誤り","actor":"ui","posted_at":"2026-12-27T07:05:04.642747Z","reverses":{"id":"01a2b651-32f5-76cd-b494-971bf6f6f17d","entry_no":2},"reversed_by":null,"corrects":null,"corrected_by":null,"documents":[],"transactions":[],"is_changeable":false},"entry":{"id":"01a2b651-338b-7389-b4cc-f6422f6a7dc8","year":2026,"entry_no":4,"entry_date":"2026-04-10","kind":"NORMAL","description":"架空の仕訳","amount":5500,"lines":[{"id":"01a2b651-338c-7768-9bf7-44810b36e8eb","line_no":1,"side":"DEBIT","account_code":"communication","account_name":"通信費","amount":5500,"partner_id":null,"partner_name":null,"tax_category_code":"purchase_taxable_standard","tax_category_name":"課税仕入 標準税率","tax_date":"2026-04-10","tax_amount":500,"invoice_status":"TRANSITIONAL","memo":null},{"id":"01a2b651-338d-755e-a702-00033b770d0d","line_no":2,"side":"CREDIT","account_code":"ordinary_deposit","account_name":"普通預金","amount":5500,"partner_id":null,"partner_name":null,"tax_category_code":null,"tax_category_name":null,"tax_date":null,"tax_amount":null,"invoice_status":null,"memo":null}],"reason":"科目の誤り","actor":"ui","posted_at":"2026-12-27T07:05:04.654868Z","reverses":null,"reversed_by":null,"corrects":{"id":"01a2b651-32f5-76cd-b494-971bf6f6f17d","entry_no":2},"corrected_by":null,"documents":[{"id":"01a2b651-333a-7486-9548-be4608a90c18","file_name":"receipt.pdf","media_type":"application/pdf"}],"transactions":[{"id":"01a2b651-31f2-72be-aeb4-35013c13037d","source_name":"事業用口座","line_date":"2026-04-10","signed_amount":-5500}],"is_changeable":true}}','2026-12-27T07:05:04.670985Z');
INSERT INTO "idempotency_key" VALUES('test-key-13','dd31bf50ea045bf0cb143efebe3cf34adf33aa16747a78a6bfde499eb31f74d4',201,'{"transaction":{"id":"01a2b651-3200-705a-beaa-62609ebdaba0","line_date":"2026-04-30","direction":"IN","amount":98790,"counterparty":"ｶ)ｶｸｳｼﾖｳｼﾞ","description":null,"status":"posted","entry":{"id":"01a2b651-33c0-72d0-b02b-76caee642d00","entry_no":5},"entry_accounts":["売上高"],"ledger_lines":[{"id":"01a2b651-31ff-762d-acf5-d1a8d5840ab9","source_id":"01a2b651-3196-77b8-9156-d3ffc1dc823a","source_name":"事業用口座","account_code":"ordinary_deposit","account_name":"普通預金","line_date":"2026-04-30","direction":"IN","amount":98790,"kind_code":"TRANSFER","counterparty":"ｶ)ｶｸｳｼﾖｳｼﾞ","description":null}],"detail_lines":[],"is_merged":false},"entry":{"id":"01a2b651-33c0-72d0-b02b-76caee642d00","year":2026,"entry_no":5,"entry_date":"2026-04-30","kind":"NORMAL","description":"架空の仕訳","amount":98790,"lines":[{"id":"01a2b651-33c0-72d0-b02b-76cb96aebdcf","line_no":1,"side":"CREDIT","account_code":"sales","account_name":"売上高","amount":98790,"partner_id":"01a2b651-315a-7634-a5ae-1d052737c3ee","partner_name":"架空商事","tax_category_code":"sale_taxable_standard","tax_category_name":"課税売上 標準税率","tax_date":"2026-04-30","tax_amount":8980,"invoice_status":null,"memo":null},{"id":"01a2b651-33c2-73c4-8a75-75fa48aabb41","line_no":2,"side":"DEBIT","account_code":"ordinary_deposit","account_name":"普通預金","amount":98790,"partner_id":null,"partner_name":null,"tax_category_code":null,"tax_category_name":null,"tax_date":null,"tax_amount":null,"invoice_status":null,"memo":null}],"reason":null,"actor":"ui","posted_at":"2026-12-27T07:05:04.707751Z","reverses":null,"reversed_by":null,"corrects":null,"corrected_by":null,"documents":[],"transactions":[{"id":"01a2b651-3200-705a-beaa-62609ebdaba0","source_name":"事業用口座","line_date":"2026-04-30","signed_amount":98790}],"is_changeable":true}}','2026-12-27T07:05:04.719297Z');
INSERT INTO "idempotency_key" VALUES('test-key-14','ff61ca35da4f0e1656c97e0beabe316f33cb084fdbb1714c05028b2848123ddc',201,'{"transaction":{"id":"01a2b651-31f5-74d1-b7cc-a7e5eb966db6","line_date":"2026-04-10","direction":"OUT","amount":3300,"counterparty":null,"description":null,"status":"posted","entry":{"id":"01a2b651-33ea-7101-b56a-7d1a7b1edd86","entry_no":6},"entry_accounts":["新聞図書費"],"ledger_lines":[{"id":"01a2b651-31f4-7345-b268-17ec7f24b26a","source_id":"01a2b651-3196-77b8-9156-d3ffc1dc823a","source_name":"事業用口座","account_code":"ordinary_deposit","account_name":"普通預金","line_date":"2026-04-10","direction":"OUT","amount":3300,"kind_code":"OTHER","counterparty":null,"description":null}],"detail_lines":[],"is_merged":false},"entry":{"id":"01a2b651-33ea-7101-b56a-7d1a7b1edd86","year":2026,"entry_no":6,"entry_date":"2026-04-10","kind":"NORMAL","description":"架空の仕訳","amount":3300,"lines":[{"id":"01a2b651-33eb-7062-a72e-f240145a751e","line_no":1,"side":"DEBIT","account_code":"books","account_name":"新聞図書費","amount":3300,"partner_id":null,"partner_name":null,"tax_category_code":"purchase_taxable_standard","tax_category_name":"課税仕入 標準税率","tax_date":"2026-04-10","tax_amount":300,"invoice_status":"TRANSITIONAL","memo":null},{"id":"01a2b651-33ec-700d-95d7-5f029872f049","line_no":2,"side":"CREDIT","account_code":"ordinary_deposit","account_name":"普通預金","amount":3300,"partner_id":null,"partner_name":null,"tax_category_code":null,"tax_category_name":null,"tax_date":null,"tax_amount":null,"invoice_status":null,"memo":null}],"reason":null,"actor":"ui","posted_at":"2026-12-27T07:05:04.749815Z","reverses":null,"reversed_by":null,"corrects":null,"corrected_by":null,"documents":[],"transactions":[{"id":"01a2b651-31f5-74d1-b7cc-a7e5eb966db6","source_name":"事業用口座","line_date":"2026-04-10","signed_amount":-3300}],"is_changeable":true}}','2026-12-27T07:05:04.762142Z');
INSERT INTO "idempotency_key" VALUES('test-key-15','24d0a6f3da9c1b0e5c487782c8487255ba807d807c286bffcdee8549d5d1c8da',201,'{"id":"01a2b651-3418-7765-bc4b-cc2d4c3a9b62","year":2026,"entry_no":7,"entry_date":"2026-04-10","kind":"REVERSAL","description":"架空の仕訳","amount":3300,"lines":[{"id":"01a2b651-3419-739e-af99-afdd43063125","line_no":1,"side":"CREDIT","account_code":"books","account_name":"新聞図書費","amount":3300,"partner_id":null,"partner_name":null,"tax_category_code":"purchase_taxable_standard","tax_category_name":"課税仕入 標準税率","tax_date":"2026-04-10","tax_amount":300,"invoice_status":"TRANSITIONAL","memo":null},{"id":"01a2b651-341a-7310-b0ec-10f23991cd06","line_no":2,"side":"DEBIT","account_code":"ordinary_deposit","account_name":"普通預金","amount":3300,"partner_id":null,"partner_name":null,"tax_category_code":null,"tax_category_name":null,"tax_date":null,"tax_amount":null,"invoice_status":null,"memo":null}],"reason":"取り消し","actor":"ui","posted_at":"2026-12-27T07:05:04.796628Z","reverses":{"id":"01a2b651-33ea-7101-b56a-7d1a7b1edd86","entry_no":6},"reversed_by":null,"corrects":null,"corrected_by":null,"documents":[],"transactions":[],"is_changeable":false}','2026-12-27T07:05:04.803590Z');
INSERT INTO "idempotency_key" VALUES('test-key-16','7ec89a45ac5a6bd292bf0bd9ee962de4da128c9597a65b9257cdf67f2cdab9b8',200,'{"id":"01a2b651-31f9-749f-8bf9-ac1efad7aa2c","line_date":"2026-04-15","direction":"OUT","amount":12000,"counterparty":null,"description":null,"status":"unposted","entry":null,"entry_accounts":[],"ledger_lines":[{"id":"01a2b651-31f8-733e-83d2-fea9db68555f","source_id":"01a2b651-3196-77b8-9156-d3ffc1dc823a","source_name":"事業用口座","account_code":"ordinary_deposit","account_name":"普通預金","line_date":"2026-04-15","direction":"OUT","amount":12000,"kind_code":"OTHER","counterparty":null,"description":null},{"id":"01a2b651-3247-726b-9da8-13af0a1dcb6b","source_id":"01a2b651-322d-7645-9080-db94689093a5","source_name":"積立口座","account_code":"time_deposit","account_name":"定期預金","line_date":"2026-04-15","direction":"IN","amount":12000,"kind_code":"OTHER","counterparty":null,"description":null}],"detail_lines":[],"is_merged":true}','2026-12-27T07:05:04.836127Z');
INSERT INTO "idempotency_key" VALUES('test-key-17','22d26cd9d0ed3440bd641d85d2347f59b32be0d3e94feac5846f5fa1704a5662',201,'{"transaction":{"id":"01a2b651-31f9-749f-8bf9-ac1efad7aa2c","line_date":"2026-04-15","direction":"OUT","amount":12000,"counterparty":null,"description":null,"status":"posted","entry":{"id":"01a2b651-3467-73af-bb19-dc021162434b","entry_no":8},"entry_accounts":[],"ledger_lines":[{"id":"01a2b651-31f8-733e-83d2-fea9db68555f","source_id":"01a2b651-3196-77b8-9156-d3ffc1dc823a","source_name":"事業用口座","account_code":"ordinary_deposit","account_name":"普通預金","line_date":"2026-04-15","direction":"OUT","amount":12000,"kind_code":"OTHER","counterparty":null,"description":null},{"id":"01a2b651-3247-726b-9da8-13af0a1dcb6b","source_id":"01a2b651-322d-7645-9080-db94689093a5","source_name":"積立口座","account_code":"time_deposit","account_name":"定期預金","line_date":"2026-04-15","direction":"IN","amount":12000,"kind_code":"OTHER","counterparty":null,"description":null}],"detail_lines":[],"is_merged":true},"entry":{"id":"01a2b651-3467-73af-bb19-dc021162434b","year":2026,"entry_no":8,"entry_date":"2026-04-15","kind":"NORMAL","description":"架空の仕訳","amount":12000,"lines":[{"id":"01a2b651-3468-76e8-a975-320afdc56001","line_no":1,"side":"DEBIT","account_code":"time_deposit","account_name":"定期預金","amount":12000,"partner_id":null,"partner_name":null,"tax_category_code":null,"tax_category_name":null,"tax_date":null,"tax_amount":null,"invoice_status":null,"memo":null},{"id":"01a2b651-3468-76e8-a975-320b10ece793","line_no":2,"side":"CREDIT","account_code":"ordinary_deposit","account_name":"普通預金","amount":12000,"partner_id":null,"partner_name":null,"tax_category_code":null,"tax_category_name":null,"tax_date":null,"tax_amount":null,"invoice_status":null,"memo":null}],"reason":null,"actor":"ui","posted_at":"2026-12-27T07:05:04.874418Z","reverses":null,"reversed_by":null,"corrects":null,"corrected_by":null,"documents":[],"transactions":[{"id":"01a2b651-31f9-749f-8bf9-ac1efad7aa2c","source_name":"事業用口座","line_date":"2026-04-15","signed_amount":-12000},{"id":"01a2b651-3248-7390-a9e8-15193911eb8c","source_name":"積立口座","line_date":"2026-04-15","signed_amount":12000}],"is_changeable":true}}','2026-12-27T07:05:04.886991Z');
INSERT INTO "idempotency_key" VALUES('test-key-18','9d8082720b43c15ae0905113d5c2e2539c6612e2bb75ade56fc4be1abc4d9e92',201,'{"id":"01a2b651-3497-772d-a332-9a885f9814f9","year":2026,"entry_no":9,"entry_date":"2026-12-31","kind":"ADJUSTMENT","description":"決算の仕訳","amount":10000,"lines":[{"id":"01a2b651-3498-7411-9c08-63b8b00aea44","line_no":1,"side":"DEBIT","account_code":"depreciation","account_name":"減価償却費","amount":10000,"partner_id":null,"partner_name":null,"tax_category_code":"purchase_out_of_scope","tax_category_name":"不課税の支払い","tax_date":"2026-12-31","tax_amount":null,"invoice_status":null,"memo":null},{"id":"01a2b651-3499-75f6-b590-837c1df11a76","line_no":2,"side":"CREDIT","account_code":"tools","account_name":"工具器具備品","amount":10000,"partner_id":null,"partner_name":null,"tax_category_code":null,"tax_category_name":null,"tax_date":null,"tax_amount":null,"invoice_status":null,"memo":null}],"reason":null,"actor":"ui","posted_at":"2026-12-27T07:05:04.923451Z","reverses":null,"reversed_by":null,"corrects":null,"corrected_by":null,"documents":[],"transactions":[],"is_changeable":true}','2026-12-27T07:05:04.929983Z');
INSERT INTO "idempotency_key" VALUES('test-key-19','0816f1845783ac861ccc5457f745718794908a70c8d130880e6be84d4df1ae9a',201,'{"name":"電気代","source_id":null,"direction":"OUT","kind_code":null,"counterparty_pattern":"カクウデンリヨク","min_amount":null,"max_amount":null,"account_code":"utilities","partner_id":null,"tax_category_code":null,"description":null,"auto_post":true,"is_active":true,"priority":10,"id":"01a2b651-34af-7512-98f3-119852c3752b"}','2026-12-27T07:05:04.948280Z');
CREATE TABLE import_file (
	id TEXT NOT NULL, 
	source_id TEXT NOT NULL, 
	document_id TEXT NOT NULL, 
	format TEXT NOT NULL, 
	period_from TEXT NOT NULL, 
	period_to TEXT NOT NULL, 
	exported_on TEXT NOT NULL, 
	opening_amount INTEGER, 
	closing_amount INTEGER, 
	new_count INTEGER NOT NULL, 
	duplicate_count INTEGER NOT NULL, 
	imported_at TEXT NOT NULL, 
	actor TEXT NOT NULL, 
	CONSTRAINT pk_import_file PRIMARY KEY (id), 
	CONSTRAINT ck_import_file_exported_on_is_date CHECK (exported_on IS NULL OR date(exported_on) IS exported_on), 
	CONSTRAINT ck_import_file_period_is_ordered CHECK (period_from <= period_to), 
	CONSTRAINT ck_import_file_period_from_is_date CHECK (period_from IS NULL OR date(period_from) IS period_from), 
	CONSTRAINT ck_import_file_period_to_is_date CHECK (period_to IS NULL OR date(period_to) IS period_to), 
	CONSTRAINT fk_import_file_document_id FOREIGN KEY(document_id) REFERENCES document (id), 
	CONSTRAINT fk_import_file_source_id FOREIGN KEY(source_id) REFERENCES import_source (id), 
	CONSTRAINT uq_import_file_document_id UNIQUE (document_id)
)
 STRICT

;
INSERT INTO "import_file" VALUES('01a2b651-31f1-74ba-a6fc-8086ec6cdfaf','01a2b651-3196-77b8-9156-d3ffc1dc823a','01a2b651-31f0-769b-9d3c-b88b689af32d','gmo_aozora_zengin_csv','2026-04-01','2026-04-30','2026-05-01',1000000,1006050,7,0,'2026-12-27T07:05:04.241092Z','ui');
INSERT INTO "import_file" VALUES('01a2b651-3247-726b-9da8-13ae5c2735de','01a2b651-322d-7645-9080-db94689093a5','01a2b651-3246-7319-b921-07946c80a5d1','gmo_aozora_zengin_csv','2026-04-01','2026-04-30','2026-05-01',1000000,1012000,1,0,'2026-12-27T07:05:04.327139Z','ui');
INSERT INTO "import_file" VALUES('01a2b651-327d-700e-be2c-8352875a329b','01a2b651-3196-77b8-9156-d3ffc1dc823a','01a2b651-327c-7440-9ce2-76f55d2ee06b','gmo_aozora_zengin_csv','2026-04-01','2026-05-31','2026-06-01',1000000,1042010,4,7,'2026-12-27T07:05:04.381173Z','ui');
CREATE TABLE import_source (
	id TEXT NOT NULL, 
	name TEXT NOT NULL, 
	nature TEXT NOT NULL, 
	ledger_account_code TEXT, 
	parent_source_id TEXT, 
	booking_started_on TEXT, 
	opened_on TEXT, 
	closed_on TEXT, 
	external_account_hash TEXT, 
	account_label TEXT, 
	CONSTRAINT pk_import_source PRIMARY KEY (id), 
	CONSTRAINT ck_import_source_detail_has_parent CHECK ((nature = 'DETAIL') = (parent_source_id IS NOT NULL)), 
	CONSTRAINT ck_import_source_ledger_has_start CHECK ((nature = 'LEDGER') = (booking_started_on IS NOT NULL)), 
	CONSTRAINT ck_import_source_ledger_has_account CHECK ((nature = 'LEDGER') = (ledger_account_code IS NOT NULL)), 
	CONSTRAINT ck_import_source_nature_is_known CHECK (nature IN ('LEDGER', 'DETAIL')), 
	CONSTRAINT ck_import_source_booking_started_on_is_date CHECK (booking_started_on IS NULL OR date(booking_started_on) IS booking_started_on), 
	CONSTRAINT ck_import_source_closed_on_is_date CHECK (closed_on IS NULL OR date(closed_on) IS closed_on), 
	CONSTRAINT ck_import_source_opened_on_is_date CHECK (opened_on IS NULL OR date(opened_on) IS opened_on), 
	CONSTRAINT fk_import_source_ledger_account_code FOREIGN KEY(ledger_account_code) REFERENCES account (code), 
	CONSTRAINT fk_import_source_parent_source_id FOREIGN KEY(parent_source_id) REFERENCES import_source (id), 
	CONSTRAINT uq_import_source_external_account_hash UNIQUE (external_account_hash), 
	CONSTRAINT uq_import_source_ledger_account_code UNIQUE (ledger_account_code), 
	CONSTRAINT uq_import_source_name UNIQUE (name)
)
 STRICT

;
INSERT INTO "import_source" VALUES('01a2b651-3196-77b8-9156-d3ffc1dc823a','事業用口座','LEDGER','ordinary_deposit',NULL,'2026-01-01',NULL,NULL,'1f433cf412360e8ab1a36f8d83f1cb32a51419833e07004f9ca962a888d12e00','999');
INSERT INTO "import_source" VALUES('01a2b651-322d-7645-9080-db94689093a5','積立口座','LEDGER','time_deposit',NULL,'2026-01-01',NULL,NULL,'34dff4c6f5eecf1238b2da7133e27d0c32f8b88c41a7e4f51167cff7239f0508','999');
CREATE TABLE journal_entry (
	id TEXT NOT NULL, 
	year INTEGER NOT NULL, 
	entry_no INTEGER, 
	entry_date TEXT NOT NULL, 
	kind TEXT NOT NULL, 
	description TEXT NOT NULL, 
	state TEXT NOT NULL, 
	adjustment_type TEXT, 
	target_year INTEGER, 
	reverses_entry_id TEXT, 
	corrects_entry_id TEXT, 
	reason TEXT, 
	actor TEXT NOT NULL, 
	posted_at TEXT, 
	CONSTRAINT pk_journal_entry PRIMARY KEY (id), 
	CONSTRAINT ck_journal_entry_reversal_has_target CHECK ((kind = 'REVERSAL') = (reverses_entry_id IS NOT NULL)), 
	CONSTRAINT ck_journal_entry_posted_has_number CHECK ((state = 'POSTED') = (entry_no IS NOT NULL) AND (state = 'POSTED') = (posted_at IS NOT NULL)), 
	CONSTRAINT ck_journal_entry_adjustment_type_is_known CHECK (adjustment_type IN ('DEPRECIATION', 'APPORTIONMENT', 'CONSUMPTION_TAX')), 
	CONSTRAINT ck_journal_entry_adjustment_has_kind CHECK (adjustment_type IS NULL OR kind = 'ADJUSTMENT'), 
	CONSTRAINT ck_journal_entry_kind_is_known CHECK (kind IN ('OPENING', 'NORMAL', 'ADJUSTMENT', 'REVERSAL')), 
	CONSTRAINT ck_journal_entry_state_is_known CHECK (state IN ('BUILDING', 'POSTED')), 
	CONSTRAINT ck_journal_entry_change_has_reason CHECK ((reverses_entry_id IS NULL AND corrects_entry_id IS NULL) OR reason IS NOT NULL), 
	CONSTRAINT ck_journal_entry_entry_date_is_date CHECK (entry_date IS NULL OR date(entry_date) IS entry_date), 
	CONSTRAINT fk_journal_entry_corrects_entry_id FOREIGN KEY(corrects_entry_id) REFERENCES journal_entry (id), 
	CONSTRAINT fk_journal_entry_reverses_entry_id FOREIGN KEY(reverses_entry_id) REFERENCES journal_entry (id), 
	CONSTRAINT fk_journal_entry_year FOREIGN KEY(year) REFERENCES fiscal_year (year), 
	CONSTRAINT uq_journal_entry_corrects_entry_id UNIQUE (corrects_entry_id), 
	CONSTRAINT uq_journal_entry_reverses_entry_id UNIQUE (reverses_entry_id), 
	CONSTRAINT uq_journal_entry_year_entry_no UNIQUE (year, entry_no)
)
 STRICT

;
INSERT INTO "journal_entry" VALUES('01a2b651-3134-701a-a150-2d3a3f68000b',2026,1,'2026-01-01','OPENING','期首残高','POSTED',NULL,NULL,NULL,NULL,NULL,'ui','2026-12-27T07:05:04.057802Z');
INSERT INTO "journal_entry" VALUES('01a2b651-32f5-76cd-b494-971bf6f6f17d',2026,2,'2026-04-10','NORMAL','架空の仕訳','POSTED',NULL,NULL,NULL,NULL,NULL,'ui','2026-12-27T07:05:04.506290Z');
INSERT INTO "journal_entry" VALUES('01a2b651-337b-75bb-a702-2413bc34dd7c',2026,3,'2026-04-10','REVERSAL','架空の仕訳','POSTED',NULL,NULL,'01a2b651-32f5-76cd-b494-971bf6f6f17d',NULL,'科目の誤り','ui','2026-12-27T07:05:04.642747Z');
INSERT INTO "journal_entry" VALUES('01a2b651-338b-7389-b4cc-f6422f6a7dc8',2026,4,'2026-04-10','NORMAL','架空の仕訳','POSTED',NULL,NULL,NULL,'01a2b651-32f5-76cd-b494-971bf6f6f17d','科目の誤り','ui','2026-12-27T07:05:04.654868Z');
INSERT INTO "journal_entry" VALUES('01a2b651-33c0-72d0-b02b-76caee642d00',2026,5,'2026-04-30','NORMAL','架空の仕訳','POSTED',NULL,NULL,NULL,NULL,NULL,'ui','2026-12-27T07:05:04.707751Z');
INSERT INTO "journal_entry" VALUES('01a2b651-33ea-7101-b56a-7d1a7b1edd86',2026,6,'2026-04-10','NORMAL','架空の仕訳','POSTED',NULL,NULL,NULL,NULL,NULL,'ui','2026-12-27T07:05:04.749815Z');
INSERT INTO "journal_entry" VALUES('01a2b651-3418-7765-bc4b-cc2d4c3a9b62',2026,7,'2026-04-10','REVERSAL','架空の仕訳','POSTED',NULL,NULL,'01a2b651-33ea-7101-b56a-7d1a7b1edd86',NULL,'取り消し','ui','2026-12-27T07:05:04.796628Z');
INSERT INTO "journal_entry" VALUES('01a2b651-3467-73af-bb19-dc021162434b',2026,8,'2026-04-15','NORMAL','架空の仕訳','POSTED',NULL,NULL,NULL,NULL,NULL,'ui','2026-12-27T07:05:04.874418Z');
INSERT INTO "journal_entry" VALUES('01a2b651-3497-772d-a332-9a885f9814f9',2026,9,'2026-12-31','ADJUSTMENT','決算の仕訳','POSTED',NULL,NULL,NULL,NULL,NULL,'ui','2026-12-27T07:05:04.923451Z');
CREATE TABLE journal_line (
	id TEXT NOT NULL, 
	entry_id TEXT NOT NULL, 
	line_no INTEGER NOT NULL, 
	side TEXT NOT NULL, 
	account_code TEXT NOT NULL, 
	amount INTEGER NOT NULL, 
	partner_id TEXT, 
	tax_category_code TEXT, 
	tax_date TEXT, 
	tax_rule_set_id TEXT, 
	tax_amount INTEGER, 
	tax_parent_line_no INTEGER, 
	invoice_status TEXT, 
	simplified_category TEXT, 
	settles_line_id TEXT, 
	memo TEXT, 
	CONSTRAINT pk_journal_line PRIMARY KEY (id), 
	CONSTRAINT ck_journal_line_invoice_status_is_known CHECK (invoice_status IN ('QUALIFIED', 'LEDGER_ONLY', 'TRANSITIONAL', 'NONE')), 
	CONSTRAINT ck_journal_line_side_is_known CHECK (side IN ('DEBIT', 'CREDIT')), 
	CONSTRAINT ck_journal_line_tax_has_date CHECK ((tax_category_code IS NULL) = (tax_date IS NULL)), 
	CONSTRAINT ck_journal_line_tax_has_amount CHECK ((tax_rule_set_id IS NULL) = (tax_amount IS NULL)), 
	CONSTRAINT ck_journal_line_amount_is_positive CHECK (amount IS NULL OR amount > 0), 
	CONSTRAINT ck_journal_line_tax_date_is_date CHECK (tax_date IS NULL OR date(tax_date) IS tax_date), 
	CONSTRAINT fk_journal_line_account_code FOREIGN KEY(account_code) REFERENCES account (code), 
	CONSTRAINT fk_journal_line_entry_id FOREIGN KEY(entry_id) REFERENCES journal_entry (id), 
	CONSTRAINT fk_journal_line_partner_id FOREIGN KEY(partner_id) REFERENCES partner (id), 
	CONSTRAINT fk_journal_line_settles_line_id FOREIGN KEY(settles_line_id) REFERENCES journal_line (id), 
	CONSTRAINT fk_journal_line_tax_category_code FOREIGN KEY(tax_category_code) REFERENCES tax_category (code), 
	CONSTRAINT fk_journal_line_tax_rule_set_id FOREIGN KEY(tax_rule_set_id) REFERENCES tax_rule_set (id), 
	CONSTRAINT uq_journal_line_entry_id_line_no UNIQUE (entry_id, line_no)
)
 STRICT

;
INSERT INTO "journal_line" VALUES('01a2b651-3136-7438-9973-b80ddcc5f613','01a2b651-3134-701a-a150-2d3a3f68000b',1,'DEBIT','ordinary_deposit',1000000,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "journal_line" VALUES('01a2b651-3137-752b-b68c-7e75585b7ee5','01a2b651-3134-701a-a150-2d3a3f68000b',2,'CREDIT','accrued_liabilities',200000,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "journal_line" VALUES('01a2b651-3138-70d6-ab58-b75af0c3e39a','01a2b651-3134-701a-a150-2d3a3f68000b',3,'CREDIT','capital',800000,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "journal_line" VALUES('01a2b651-32f6-76ac-bb4d-73a3c3485df6','01a2b651-32f5-76cd-b494-971bf6f6f17d',1,'DEBIT','supplies',5500,NULL,'purchase_taxable_standard','2026-04-10','01a2b651-30a8-757d-aa2f-6cc318514e14',500,NULL,'TRANSITIONAL',NULL,NULL,NULL);
INSERT INTO "journal_line" VALUES('01a2b651-32f8-76cb-9e83-480a53c01a13','01a2b651-32f5-76cd-b494-971bf6f6f17d',2,'CREDIT','ordinary_deposit',5500,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "journal_line" VALUES('01a2b651-337d-72af-9698-5eb91315e2b2','01a2b651-337b-75bb-a702-2413bc34dd7c',1,'CREDIT','supplies',5500,NULL,'purchase_taxable_standard','2026-04-10','01a2b651-30a8-757d-aa2f-6cc318514e14',500,NULL,'TRANSITIONAL',NULL,NULL,NULL);
INSERT INTO "journal_line" VALUES('01a2b651-3380-70aa-aa5c-603bfa2db863','01a2b651-337b-75bb-a702-2413bc34dd7c',2,'DEBIT','ordinary_deposit',5500,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "journal_line" VALUES('01a2b651-338c-7768-9bf7-44810b36e8eb','01a2b651-338b-7389-b4cc-f6422f6a7dc8',1,'DEBIT','communication',5500,NULL,'purchase_taxable_standard','2026-04-10','01a2b651-30a8-757d-aa2f-6cc318514e14',500,NULL,'TRANSITIONAL',NULL,NULL,NULL);
INSERT INTO "journal_line" VALUES('01a2b651-338d-755e-a702-00033b770d0d','01a2b651-338b-7389-b4cc-f6422f6a7dc8',2,'CREDIT','ordinary_deposit',5500,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "journal_line" VALUES('01a2b651-33c0-72d0-b02b-76cb96aebdcf','01a2b651-33c0-72d0-b02b-76caee642d00',1,'CREDIT','sales',98790,'01a2b651-315a-7634-a5ae-1d052737c3ee','sale_taxable_standard','2026-04-30','01a2b651-30a8-757d-aa2f-6cc318514e14',8980,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "journal_line" VALUES('01a2b651-33c2-73c4-8a75-75fa48aabb41','01a2b651-33c0-72d0-b02b-76caee642d00',2,'DEBIT','ordinary_deposit',98790,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "journal_line" VALUES('01a2b651-33eb-7062-a72e-f240145a751e','01a2b651-33ea-7101-b56a-7d1a7b1edd86',1,'DEBIT','books',3300,NULL,'purchase_taxable_standard','2026-04-10','01a2b651-30a8-757d-aa2f-6cc318514e14',300,NULL,'TRANSITIONAL',NULL,NULL,NULL);
INSERT INTO "journal_line" VALUES('01a2b651-33ec-700d-95d7-5f029872f049','01a2b651-33ea-7101-b56a-7d1a7b1edd86',2,'CREDIT','ordinary_deposit',3300,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "journal_line" VALUES('01a2b651-3419-739e-af99-afdd43063125','01a2b651-3418-7765-bc4b-cc2d4c3a9b62',1,'CREDIT','books',3300,NULL,'purchase_taxable_standard','2026-04-10','01a2b651-30a8-757d-aa2f-6cc318514e14',300,NULL,'TRANSITIONAL',NULL,NULL,NULL);
INSERT INTO "journal_line" VALUES('01a2b651-341a-7310-b0ec-10f23991cd06','01a2b651-3418-7765-bc4b-cc2d4c3a9b62',2,'DEBIT','ordinary_deposit',3300,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "journal_line" VALUES('01a2b651-3468-76e8-a975-320afdc56001','01a2b651-3467-73af-bb19-dc021162434b',1,'DEBIT','time_deposit',12000,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "journal_line" VALUES('01a2b651-3468-76e8-a975-320b10ece793','01a2b651-3467-73af-bb19-dc021162434b',2,'CREDIT','ordinary_deposit',12000,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "journal_line" VALUES('01a2b651-3498-7411-9c08-63b8b00aea44','01a2b651-3497-772d-a332-9a885f9814f9',1,'DEBIT','depreciation',10000,NULL,'purchase_out_of_scope','2026-12-31',NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "journal_line" VALUES('01a2b651-3499-75f6-b590-837c1df11a76','01a2b651-3497-772d-a332-9a885f9814f9',2,'CREDIT','tools',10000,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL);
CREATE TABLE partner (
	id TEXT NOT NULL, 
	name TEXT NOT NULL, 
	name_kana TEXT, 
	address TEXT, 
	corporate_number TEXT, 
	default_account_code TEXT, 
	is_active INTEGER NOT NULL, 
	CONSTRAINT pk_partner PRIMARY KEY (id), 
	CONSTRAINT ck_partner_is_active_is_flag CHECK (is_active IN (0, 1)), 
	CONSTRAINT fk_partner_default_account_code FOREIGN KEY(default_account_code) REFERENCES account (code), 
	CONSTRAINT uq_partner_name UNIQUE (name)
)
 STRICT

;
INSERT INTO "partner" VALUES('01a2b651-315a-7634-a5ae-1d052737c3ee','架空商事',NULL,NULL,NULL,NULL,1);
CREATE TABLE partner_alias (
	id TEXT NOT NULL, 
	partner_id TEXT NOT NULL, 
	alias TEXT NOT NULL, 
	alias_norm TEXT NOT NULL, 
	CONSTRAINT pk_partner_alias PRIMARY KEY (id), 
	CONSTRAINT fk_partner_alias_partner_id FOREIGN KEY(partner_id) REFERENCES partner (id), 
	CONSTRAINT uq_partner_alias_alias_norm UNIQUE (alias_norm)
)
 STRICT

;
INSERT INTO "partner_alias" VALUES('01a2b651-315e-74eb-adb3-2440f960e061','01a2b651-315a-7634-a5ae-1d052737c3ee','カクウシヨウジ','カクウシヨウジ');
CREATE TABLE partner_invoice_registration (
	id TEXT NOT NULL, 
	partner_id TEXT NOT NULL, 
	registration_no TEXT NOT NULL, 
	valid_from TEXT NOT NULL, 
	valid_to TEXT DEFAULT '9999-12-31' NOT NULL, 
	CONSTRAINT pk_partner_invoice_registration PRIMARY KEY (id), 
	CONSTRAINT ck_partner_invoice_registration_period_is_ordered CHECK (valid_from <= valid_to), 
	CONSTRAINT ck_partner_invoice_registration_valid_from_is_date CHECK (valid_from IS NULL OR date(valid_from) IS valid_from), 
	CONSTRAINT ck_partner_invoice_registration_valid_to_is_date CHECK (valid_to IS NULL OR date(valid_to) IS valid_to), 
	CONSTRAINT fk_partner_invoice_registration_partner_id FOREIGN KEY(partner_id) REFERENCES partner (id)
)
 STRICT

;
INSERT INTO "partner_invoice_registration" VALUES('01a2b651-315f-7031-884f-5e9fa7390fac','01a2b651-315a-7634-a5ae-1d052737c3ee','T1234567890123','2023-10-01','9999-12-31');
CREATE TABLE posting_rule (
	id TEXT NOT NULL, 
	name TEXT NOT NULL, 
	source_id TEXT, 
	direction TEXT, 
	kind_code TEXT, 
	counterparty_pattern TEXT, 
	min_amount INTEGER, 
	max_amount INTEGER, 
	account_code TEXT NOT NULL, 
	partner_id TEXT, 
	tax_category_code TEXT, 
	description TEXT, 
	auto_post INTEGER NOT NULL, 
	is_active INTEGER NOT NULL, 
	priority INTEGER NOT NULL, 
	CONSTRAINT pk_posting_rule PRIMARY KEY (id), 
	CONSTRAINT ck_posting_rule_direction_is_known CHECK (direction IN ('IN', 'OUT')), 
	CONSTRAINT ck_posting_rule_kind_code_is_known CHECK (kind_code IN ('CASH', 'TRANSFER', 'DIRECT_DEBIT', 'OTHER', 'CORRECTION')), 
	CONSTRAINT ck_posting_rule_auto_post_is_flag CHECK (auto_post IN (0, 1)), 
	CONSTRAINT ck_posting_rule_is_active_is_flag CHECK (is_active IN (0, 1)), 
	CONSTRAINT ck_posting_rule_max_amount_is_positive CHECK (max_amount IS NULL OR max_amount > 0), 
	CONSTRAINT ck_posting_rule_amounts_are_ordered CHECK (min_amount IS NULL OR max_amount IS NULL OR min_amount <= max_amount), 
	CONSTRAINT ck_posting_rule_min_amount_is_positive CHECK (min_amount IS NULL OR min_amount > 0), 
	CONSTRAINT fk_posting_rule_account_code FOREIGN KEY(account_code) REFERENCES account (code), 
	CONSTRAINT fk_posting_rule_partner_id FOREIGN KEY(partner_id) REFERENCES partner (id), 
	CONSTRAINT fk_posting_rule_source_id FOREIGN KEY(source_id) REFERENCES import_source (id), 
	CONSTRAINT fk_posting_rule_tax_category_code FOREIGN KEY(tax_category_code) REFERENCES tax_category (code)
)
 STRICT

;
INSERT INTO "posting_rule" VALUES('01a2b651-34af-7512-98f3-119852c3752b','電気代',NULL,'OUT',NULL,'カクウデンリヨク',NULL,NULL,'utilities',NULL,NULL,NULL,1,1,10);
CREATE TABLE source_line (
	id TEXT NOT NULL, 
	source_id TEXT NOT NULL, 
	line_date TEXT NOT NULL, 
	direction TEXT NOT NULL, 
	amount INTEGER NOT NULL, 
	balance_amount INTEGER, 
	identity_key TEXT NOT NULL, 
	occurrence_no INTEGER NOT NULL, 
	kind_code TEXT NOT NULL, 
	counterparty_raw TEXT, 
	counterparty_norm TEXT, 
	description TEXT, 
	original_amount TEXT, 
	original_currency TEXT, 
	state TEXT NOT NULL, 
	superseded_by_id TEXT, 
	excluded_at TEXT, 
	excluded_reason TEXT, 
	CONSTRAINT pk_source_line PRIMARY KEY (id), 
	CONSTRAINT ck_source_line_direction_is_known CHECK (direction IN ('IN', 'OUT')), 
	CONSTRAINT ck_source_line_kind_code_is_known CHECK (kind_code IN ('CASH', 'TRANSFER', 'DIRECT_DEBIT', 'OTHER', 'CORRECTION')), 
	CONSTRAINT ck_source_line_state_is_known CHECK (state IN ('CONFIRMED', 'PENDING', 'SUPERSEDED')), 
	CONSTRAINT ck_source_line_exclusion_has_reason CHECK ((excluded_at IS NULL) = (excluded_reason IS NULL)), 
	CONSTRAINT ck_source_line_amount_is_positive CHECK (amount IS NULL OR amount > 0), 
	CONSTRAINT ck_source_line_line_date_is_date CHECK (line_date IS NULL OR date(line_date) IS line_date), 
	CONSTRAINT fk_source_line_source_id FOREIGN KEY(source_id) REFERENCES import_source (id), 
	CONSTRAINT fk_source_line_superseded_by_id FOREIGN KEY(superseded_by_id) REFERENCES source_line (id), 
	CONSTRAINT uq_source_line_source_id_identity_key_occurrence_no UNIQUE (source_id, identity_key, occurrence_no)
)
 STRICT

;
INSERT INTO "source_line" VALUES('01a2b651-31f1-74ba-a6fc-8087823c385d','01a2b651-3196-77b8-9156-d3ffc1dc823a','2026-04-10','OUT',5500,994500,'2026-04-10|OUT|5500|994500',1,'OTHER',NULL,NULL,NULL,NULL,NULL,'CONFIRMED',NULL,NULL,NULL);
INSERT INTO "source_line" VALUES('01a2b651-31f4-7345-b268-17ec7f24b26a','01a2b651-3196-77b8-9156-d3ffc1dc823a','2026-04-10','OUT',3300,991200,'2026-04-10|OUT|3300|991200',1,'OTHER',NULL,NULL,NULL,NULL,NULL,'CONFIRMED',NULL,NULL,NULL);
INSERT INTO "source_line" VALUES('01a2b651-31f6-7231-8d14-dc9734a5efc1','01a2b651-3196-77b8-9156-d3ffc1dc823a','2026-04-10','OUT',3300,987900,'2026-04-10|OUT|3300|987900',1,'OTHER',NULL,NULL,NULL,NULL,NULL,'CONFIRMED',NULL,NULL,NULL);
INSERT INTO "source_line" VALUES('01a2b651-31f8-733e-83d2-fea9db68555f','01a2b651-3196-77b8-9156-d3ffc1dc823a','2026-04-15','OUT',12000,975900,'2026-04-15|OUT|12000|975900',1,'OTHER',NULL,NULL,NULL,NULL,NULL,'CONFIRMED',NULL,NULL,NULL);
INSERT INTO "source_line" VALUES('01a2b651-31fa-74f9-981f-fcb30ef8ef3d','01a2b651-3196-77b8-9156-d3ffc1dc823a','2026-04-18','OUT',8640,967260,'2026-04-18|OUT|8640|967260',1,'DIRECT_DEBIT','ｶｸｳﾃﾞﾝﾘﾖｸ(ｶ','カクウデンリヨク',NULL,NULL,NULL,'CONFIRMED',NULL,NULL,NULL);
INSERT INTO "source_line" VALUES('01a2b651-31fd-7025-9c1c-e40b51344a15','01a2b651-3196-77b8-9156-d3ffc1dc823a','2026-04-25','OUT',60000,907260,'2026-04-25|OUT|60000|907260',1,'TRANSFER','ｶｸｳﾌﾄﾞｳｻﾝ(ﾕ','カクウフドウサン',NULL,NULL,NULL,'CONFIRMED',NULL,NULL,NULL);
INSERT INTO "source_line" VALUES('01a2b651-31ff-762d-acf5-d1a8d5840ab9','01a2b651-3196-77b8-9156-d3ffc1dc823a','2026-04-30','IN',98790,1006050,'2026-04-30|IN|98790|1006050',1,'TRANSFER','ｶ)ｶｸｳｼﾖｳｼﾞ','カクウシヨウジ',NULL,NULL,NULL,'CONFIRMED',NULL,NULL,NULL);
INSERT INTO "source_line" VALUES('01a2b651-3247-726b-9da8-13af0a1dcb6b','01a2b651-322d-7645-9080-db94689093a5','2026-04-15','IN',12000,1012000,'2026-04-15|IN|12000|1012000',1,'OTHER',NULL,NULL,NULL,NULL,NULL,'CONFIRMED',NULL,NULL,NULL);
INSERT INTO "source_line" VALUES('01a2b651-3281-7281-aa06-127a7014b27a','01a2b651-3196-77b8-9156-d3ffc1dc823a','2026-05-07','OUT',4320,1001730,'2026-05-07|OUT|4320|1001730',1,'OTHER',NULL,NULL,NULL,NULL,NULL,'CONFIRMED',NULL,NULL,NULL);
INSERT INTO "source_line" VALUES('01a2b651-3283-7339-af89-4248d22acd19','01a2b651-3196-77b8-9156-d3ffc1dc823a','2026-05-18','OUT',9720,992010,'2026-05-18|OUT|9720|992010',1,'DIRECT_DEBIT','ｶｸｳﾃﾞﾝﾘﾖｸ(ｶ','カクウデンリヨク',NULL,NULL,NULL,'CONFIRMED',NULL,NULL,NULL);
INSERT INTO "source_line" VALUES('01a2b651-3285-7339-9dfe-8231804f5f15','01a2b651-3196-77b8-9156-d3ffc1dc823a','2026-05-25','OUT',60000,932010,'2026-05-25|OUT|60000|932010',1,'TRANSFER','ｶｸｳﾌﾄﾞｳｻﾝ(ﾕ','カクウフドウサン',NULL,NULL,NULL,'CONFIRMED',NULL,NULL,NULL);
INSERT INTO "source_line" VALUES('01a2b651-3287-7548-b9a4-ea88969a2ce0','01a2b651-3196-77b8-9156-d3ffc1dc823a','2026-05-29','IN',110000,1042010,'2026-05-29|IN|110000|1042010',1,'TRANSFER','ｶ)ｶｸｳｼﾖｳｼﾞ','カクウシヨウジ',NULL,NULL,NULL,'CONFIRMED',NULL,NULL,NULL);
CREATE TABLE source_line_origin (
	import_file_id TEXT NOT NULL, 
	row_no INTEGER NOT NULL, 
	source_line_id TEXT NOT NULL, 
	raw_json TEXT NOT NULL, 
	CONSTRAINT pk_source_line_origin PRIMARY KEY (import_file_id, row_no), 
	CONSTRAINT fk_source_line_origin_import_file_id FOREIGN KEY(import_file_id) REFERENCES import_file (id), 
	CONSTRAINT fk_source_line_origin_source_line_id FOREIGN KEY(source_line_id) REFERENCES source_line (id)
)
 STRICT

;
INSERT INTO "source_line_origin" VALUES('01a2b651-31f1-74ba-a6fc-8086ec6cdfaf',2,'01a2b651-31f1-74ba-a6fc-8087823c385d','["2", "1", "080410", "080410", "2", "18", "5500", "0", "", "", "", "", "", "", "", "", "", "", "", ""]');
INSERT INTO "source_line_origin" VALUES('01a2b651-31f1-74ba-a6fc-8086ec6cdfaf',3,'01a2b651-31f4-7345-b268-17ec7f24b26a','["2", "2", "080410", "080410", "2", "18", "3300", "0", "", "", "", "", "", "", "", "", "", "", "", ""]');
INSERT INTO "source_line_origin" VALUES('01a2b651-31f1-74ba-a6fc-8086ec6cdfaf',4,'01a2b651-31f6-7231-8d14-dc9734a5efc1','["2", "3", "080410", "080410", "2", "18", "3300", "0", "", "", "", "", "", "", "", "", "", "", "", ""]');
INSERT INTO "source_line_origin" VALUES('01a2b651-31f1-74ba-a6fc-8086ec6cdfaf',5,'01a2b651-31f8-733e-83d2-fea9db68555f','["2", "4", "080415", "080415", "2", "18", "12000", "0", "", "", "", "", "", "", "", "", "", "", "", ""]');
INSERT INTO "source_line_origin" VALUES('01a2b651-31f1-74ba-a6fc-8086ec6cdfaf',6,'01a2b651-31fa-74f9-981f-fcb30ef8ef3d','["2", "5", "080418", "080418", "2", "14", "8640", "0", "", "", "", "", "", "", "ｶｸｳﾃﾞﾝﾘﾖｸ(ｶ", "", "", "", "", ""]');
INSERT INTO "source_line_origin" VALUES('01a2b651-31f1-74ba-a6fc-8086ec6cdfaf',7,'01a2b651-31fd-7025-9c1c-e40b51344a15','["2", "6", "080425", "080425", "2", "11", "60000", "0", "", "", "", "", "", "", "ｶｸｳﾌﾄﾞｳｻﾝ(ﾕ", "", "", "", "", ""]');
INSERT INTO "source_line_origin" VALUES('01a2b651-31f1-74ba-a6fc-8086ec6cdfaf',8,'01a2b651-31ff-762d-acf5-d1a8d5840ab9','["2", "7", "080430", "080430", "1", "11", "98790", "0", "", "", "", "", "", "", "ｶ)ｶｸｳｼﾖｳｼﾞ", "", "", "", "", ""]');
INSERT INTO "source_line_origin" VALUES('01a2b651-3247-726b-9da8-13ae5c2735de',2,'01a2b651-3247-726b-9da8-13af0a1dcb6b','["2", "1", "080415", "080415", "1", "18", "12000", "0", "", "", "", "", "", "", "", "", "", "", "", ""]');
INSERT INTO "source_line_origin" VALUES('01a2b651-327d-700e-be2c-8352875a329b',2,'01a2b651-31f1-74ba-a6fc-8087823c385d','["2", "1", "080410", "080410", "2", "18", "5500", "0", "", "", "", "", "", "", "", "", "", "", "", ""]');
INSERT INTO "source_line_origin" VALUES('01a2b651-327d-700e-be2c-8352875a329b',3,'01a2b651-31f4-7345-b268-17ec7f24b26a','["2", "2", "080410", "080410", "2", "18", "3300", "0", "", "", "", "", "", "", "", "", "", "", "", ""]');
INSERT INTO "source_line_origin" VALUES('01a2b651-327d-700e-be2c-8352875a329b',4,'01a2b651-31f6-7231-8d14-dc9734a5efc1','["2", "3", "080410", "080410", "2", "18", "3300", "0", "", "", "", "", "", "", "", "", "", "", "", ""]');
INSERT INTO "source_line_origin" VALUES('01a2b651-327d-700e-be2c-8352875a329b',5,'01a2b651-31f8-733e-83d2-fea9db68555f','["2", "4", "080415", "080415", "2", "18", "12000", "0", "", "", "", "", "", "", "", "", "", "", "", ""]');
INSERT INTO "source_line_origin" VALUES('01a2b651-327d-700e-be2c-8352875a329b',6,'01a2b651-31fa-74f9-981f-fcb30ef8ef3d','["2", "5", "080418", "080418", "2", "14", "8640", "0", "", "", "", "", "", "", "ｶｸｳﾃﾞﾝﾘﾖｸ(ｶ", "", "", "", "", ""]');
INSERT INTO "source_line_origin" VALUES('01a2b651-327d-700e-be2c-8352875a329b',7,'01a2b651-31fd-7025-9c1c-e40b51344a15','["2", "6", "080425", "080425", "2", "11", "60000", "0", "", "", "", "", "", "", "ｶｸｳﾌﾄﾞｳｻﾝ(ﾕ", "", "", "", "", ""]');
INSERT INTO "source_line_origin" VALUES('01a2b651-327d-700e-be2c-8352875a329b',8,'01a2b651-31ff-762d-acf5-d1a8d5840ab9','["2", "7", "080430", "080430", "1", "11", "98790", "0", "", "", "", "", "", "", "ｶ)ｶｸｳｼﾖｳｼﾞ", "", "", "", "", ""]');
INSERT INTO "source_line_origin" VALUES('01a2b651-327d-700e-be2c-8352875a329b',9,'01a2b651-3281-7281-aa06-127a7014b27a','["2", "8", "080507", "080507", "2", "18", "4320", "0", "", "", "", "", "", "", "", "", "", "", "", ""]');
INSERT INTO "source_line_origin" VALUES('01a2b651-327d-700e-be2c-8352875a329b',10,'01a2b651-3283-7339-af89-4248d22acd19','["2", "9", "080518", "080518", "2", "14", "9720", "0", "", "", "", "", "", "", "ｶｸｳﾃﾞﾝﾘﾖｸ(ｶ", "", "", "", "", ""]');
INSERT INTO "source_line_origin" VALUES('01a2b651-327d-700e-be2c-8352875a329b',11,'01a2b651-3285-7339-9dfe-8231804f5f15','["2", "10", "080525", "080525", "2", "11", "60000", "0", "", "", "", "", "", "", "ｶｸｳﾌﾄﾞｳｻﾝ(ﾕ", "", "", "", "", ""]');
INSERT INTO "source_line_origin" VALUES('01a2b651-327d-700e-be2c-8352875a329b',12,'01a2b651-3287-7548-b9a4-ea88969a2ce0','["2", "11", "080529", "080529", "1", "11", "110000", "0", "", "", "", "", "", "", "ｶ)ｶｸｳｼﾖｳｼﾞ", "", "", "", "", ""]');
CREATE TABLE tax_category (
	code TEXT NOT NULL, 
	name TEXT NOT NULL, 
	side TEXT NOT NULL, 
	treatment TEXT NOT NULL, 
	rate_kind TEXT, 
	sort_order INTEGER NOT NULL, 
	CONSTRAINT pk_tax_category PRIMARY KEY (code), 
	CONSTRAINT ck_tax_category_taxable_has_rate CHECK ((treatment = 'TAXABLE') = (rate_kind IS NOT NULL)), 
	CONSTRAINT ck_tax_category_rate_kind_is_known CHECK (rate_kind IN ('STANDARD', 'REDUCED_FOOD', 'REDUCED_NEWSPAPER')), 
	CONSTRAINT ck_tax_category_side_is_known CHECK (side IN ('SALE', 'SALE_RETURN', 'PURCHASE', 'PURCHASE_RETURN', 'BAD_DEBT', 'BAD_DEBT_RECOVERY')), 
	CONSTRAINT ck_tax_category_treatment_is_known CHECK (treatment IN ('TAXABLE', 'EXPORT', 'EXEMPT', 'OUT_OF_SCOPE'))
)
 STRICT

;
INSERT INTO "tax_category" VALUES('sale_taxable_standard','課税売上 標準税率','SALE','TAXABLE','STANDARD',0);
INSERT INTO "tax_category" VALUES('sale_taxable_reduced_food','課税売上 軽減税率（飲食料品）','SALE','TAXABLE','REDUCED_FOOD',1);
INSERT INTO "tax_category" VALUES('sale_taxable_reduced_news','課税売上 軽減税率（新聞）','SALE','TAXABLE','REDUCED_NEWSPAPER',2);
INSERT INTO "tax_category" VALUES('sale_return_taxable_standard','課税売上の返品と値引き 標準税率','SALE_RETURN','TAXABLE','STANDARD',3);
INSERT INTO "tax_category" VALUES('sale_return_taxable_reduced_food','課税売上の返品と値引き 軽減税率（飲食料品）','SALE_RETURN','TAXABLE','REDUCED_FOOD',4);
INSERT INTO "tax_category" VALUES('sale_return_taxable_reduced_news','課税売上の返品と値引き 軽減税率（新聞）','SALE_RETURN','TAXABLE','REDUCED_NEWSPAPER',5);
INSERT INTO "tax_category" VALUES('purchase_taxable_standard','課税仕入 標準税率','PURCHASE','TAXABLE','STANDARD',6);
INSERT INTO "tax_category" VALUES('purchase_taxable_reduced_food','課税仕入 軽減税率（飲食料品）','PURCHASE','TAXABLE','REDUCED_FOOD',7);
INSERT INTO "tax_category" VALUES('purchase_taxable_reduced_news','課税仕入 軽減税率（新聞）','PURCHASE','TAXABLE','REDUCED_NEWSPAPER',8);
INSERT INTO "tax_category" VALUES('purchase_return_taxable_standard','課税仕入の返品と値引き 標準税率','PURCHASE_RETURN','TAXABLE','STANDARD',9);
INSERT INTO "tax_category" VALUES('purchase_return_taxable_reduced_food','課税仕入の返品と値引き 軽減税率（飲食料品）','PURCHASE_RETURN','TAXABLE','REDUCED_FOOD',10);
INSERT INTO "tax_category" VALUES('purchase_return_taxable_reduced_news','課税仕入の返品と値引き 軽減税率（新聞）','PURCHASE_RETURN','TAXABLE','REDUCED_NEWSPAPER',11);
INSERT INTO "tax_category" VALUES('bad_debt_taxable_standard','課税売上の貸倒れ 標準税率','BAD_DEBT','TAXABLE','STANDARD',12);
INSERT INTO "tax_category" VALUES('bad_debt_taxable_reduced_food','課税売上の貸倒れ 軽減税率（飲食料品）','BAD_DEBT','TAXABLE','REDUCED_FOOD',13);
INSERT INTO "tax_category" VALUES('bad_debt_taxable_reduced_news','課税売上の貸倒れ 軽減税率（新聞）','BAD_DEBT','TAXABLE','REDUCED_NEWSPAPER',14);
INSERT INTO "tax_category" VALUES('bad_debt_recovery_taxable_standard','貸倒れの回収 標準税率','BAD_DEBT_RECOVERY','TAXABLE','STANDARD',15);
INSERT INTO "tax_category" VALUES('bad_debt_recovery_taxable_reduced_food','貸倒れの回収 軽減税率（飲食料品）','BAD_DEBT_RECOVERY','TAXABLE','REDUCED_FOOD',16);
INSERT INTO "tax_category" VALUES('bad_debt_recovery_taxable_reduced_news','貸倒れの回収 軽減税率（新聞）','BAD_DEBT_RECOVERY','TAXABLE','REDUCED_NEWSPAPER',17);
INSERT INTO "tax_category" VALUES('sale_export','輸出免税売上','SALE','EXPORT',NULL,18);
INSERT INTO "tax_category" VALUES('sale_exempt','非課税売上','SALE','EXEMPT',NULL,19);
INSERT INTO "tax_category" VALUES('sale_out_of_scope','不課税の収入','SALE','OUT_OF_SCOPE',NULL,20);
INSERT INTO "tax_category" VALUES('purchase_exempt','非課税仕入','PURCHASE','EXEMPT',NULL,21);
INSERT INTO "tax_category" VALUES('purchase_out_of_scope','不課税の支払い','PURCHASE','OUT_OF_SCOPE',NULL,22);
CREATE TABLE tax_rule (
	code TEXT NOT NULL, 
	name TEXT NOT NULL, 
	date_basis TEXT NOT NULL, 
	rounding TEXT, 
	rounding_unit INTEGER, 
	CONSTRAINT pk_tax_rule PRIMARY KEY (code), 
	CONSTRAINT ck_tax_rule_ck_tax_rule_date_basis CHECK (date_basis IN ('TAX_YEAR', 'TRANSACTION_DATE', 'PAYMENT_DATE', 'ACQUISITION_DATE')), 
	CONSTRAINT ck_tax_rule_ck_tax_rule_rounding CHECK (rounding IN ('FLOOR', 'CEIL', 'HALF_UP')), 
	CONSTRAINT ck_tax_rule_ck_tax_rule_rounding_unit CHECK ((rounding IS NULL) = (rounding_unit IS NULL) AND rounding_unit > 0)
)
 STRICT

;
INSERT INTO "tax_rule" VALUES('consumption_tax_rate','消費税率','TRANSACTION_DATE','FLOOR',1);
INSERT INTO "tax_rule" VALUES('transitional_credit_ratio','インボイスの無い仕入れの控除割合','TRANSACTION_DATE','FLOOR',1);
INSERT INTO "tax_rule" VALUES('consumption_tax_special_ratio','2割特例と3割特例の控除割合','TAX_YEAR','FLOOR',1);
INSERT INTO "tax_rule" VALUES('deemed_purchase_ratio','みなし仕入率','TAX_YEAR','FLOOR',1);
CREATE TABLE tax_rule_row (
	set_id TEXT NOT NULL, 
	key1 TEXT NOT NULL, 
	key2 TEXT NOT NULL, 
	lower_amount INTEGER NOT NULL, 
	upper_amount INTEGER, 
	amount INTEGER, 
	pre_divisor INTEGER, 
	pre_unit INTEGER, 
	rate_num INTEGER, 
	rate_den INTEGER, 
	offset_amount INTEGER, 
	CONSTRAINT pk_tax_rule_row PRIMARY KEY (set_id, key1, key2, lower_amount), 
	CONSTRAINT ck_tax_rule_row_ck_tax_rule_row_rate CHECK ((rate_num IS NULL) = (rate_den IS NULL) AND rate_num >= 0 AND rate_den > 0), 
	CONSTRAINT ck_tax_rule_row_ck_tax_rule_row_band CHECK (upper_amount > lower_amount), 
	CONSTRAINT fk_tax_rule_row_set_id FOREIGN KEY(set_id) REFERENCES tax_rule_set (id) ON DELETE CASCADE
)
 STRICT

;
INSERT INTO "tax_rule_row" VALUES('01a2b651-30a8-757d-aa2f-6cc318514e14','REDUCED_FOOD','LOCAL',0,NULL,NULL,NULL,NULL,176,10000,NULL);
INSERT INTO "tax_rule_row" VALUES('01a2b651-30a8-757d-aa2f-6cc318514e14','REDUCED_FOOD','NATIONAL',0,NULL,NULL,NULL,NULL,624,10000,NULL);
INSERT INTO "tax_rule_row" VALUES('01a2b651-30a8-757d-aa2f-6cc318514e14','REDUCED_FOOD','TOTAL',0,NULL,NULL,NULL,NULL,800,10000,NULL);
INSERT INTO "tax_rule_row" VALUES('01a2b651-30a8-757d-aa2f-6cc318514e14','REDUCED_NEWSPAPER','LOCAL',0,NULL,NULL,NULL,NULL,176,10000,NULL);
INSERT INTO "tax_rule_row" VALUES('01a2b651-30a8-757d-aa2f-6cc318514e14','REDUCED_NEWSPAPER','NATIONAL',0,NULL,NULL,NULL,NULL,624,10000,NULL);
INSERT INTO "tax_rule_row" VALUES('01a2b651-30a8-757d-aa2f-6cc318514e14','REDUCED_NEWSPAPER','TOTAL',0,NULL,NULL,NULL,NULL,800,10000,NULL);
INSERT INTO "tax_rule_row" VALUES('01a2b651-30a8-757d-aa2f-6cc318514e14','STANDARD','LOCAL',0,NULL,NULL,NULL,NULL,220,10000,NULL);
INSERT INTO "tax_rule_row" VALUES('01a2b651-30a8-757d-aa2f-6cc318514e14','STANDARD','NATIONAL',0,NULL,NULL,NULL,NULL,780,10000,NULL);
INSERT INTO "tax_rule_row" VALUES('01a2b651-30a8-757d-aa2f-6cc318514e14','STANDARD','TOTAL',0,NULL,NULL,NULL,NULL,1000,10000,NULL);
INSERT INTO "tax_rule_row" VALUES('01a2b651-30ae-7411-bcc5-f4d7483e870d','REDUCED_FOOD','LOCAL',0,NULL,NULL,NULL,NULL,22,10000,NULL);
INSERT INTO "tax_rule_row" VALUES('01a2b651-30ae-7411-bcc5-f4d7483e870d','REDUCED_FOOD','NATIONAL',0,NULL,NULL,NULL,NULL,78,10000,NULL);
INSERT INTO "tax_rule_row" VALUES('01a2b651-30ae-7411-bcc5-f4d7483e870d','REDUCED_FOOD','TOTAL',0,NULL,NULL,NULL,NULL,100,10000,NULL);
INSERT INTO "tax_rule_row" VALUES('01a2b651-30ae-7411-bcc5-f4d7483e870d','REDUCED_NEWSPAPER','LOCAL',0,NULL,NULL,NULL,NULL,176,10000,NULL);
INSERT INTO "tax_rule_row" VALUES('01a2b651-30ae-7411-bcc5-f4d7483e870d','REDUCED_NEWSPAPER','NATIONAL',0,NULL,NULL,NULL,NULL,624,10000,NULL);
INSERT INTO "tax_rule_row" VALUES('01a2b651-30ae-7411-bcc5-f4d7483e870d','REDUCED_NEWSPAPER','TOTAL',0,NULL,NULL,NULL,NULL,800,10000,NULL);
INSERT INTO "tax_rule_row" VALUES('01a2b651-30ae-7411-bcc5-f4d7483e870d','STANDARD','LOCAL',0,NULL,NULL,NULL,NULL,220,10000,NULL);
INSERT INTO "tax_rule_row" VALUES('01a2b651-30ae-7411-bcc5-f4d7483e870d','STANDARD','NATIONAL',0,NULL,NULL,NULL,NULL,780,10000,NULL);
INSERT INTO "tax_rule_row" VALUES('01a2b651-30ae-7411-bcc5-f4d7483e870d','STANDARD','TOTAL',0,NULL,NULL,NULL,NULL,1000,10000,NULL);
INSERT INTO "tax_rule_row" VALUES('01a2b651-30b0-7404-92da-3a5ae865b228','REDUCED_FOOD','LOCAL',0,NULL,NULL,NULL,NULL,176,10000,NULL);
INSERT INTO "tax_rule_row" VALUES('01a2b651-30b0-7404-92da-3a5ae865b228','REDUCED_FOOD','NATIONAL',0,NULL,NULL,NULL,NULL,624,10000,NULL);
INSERT INTO "tax_rule_row" VALUES('01a2b651-30b0-7404-92da-3a5ae865b228','REDUCED_FOOD','TOTAL',0,NULL,NULL,NULL,NULL,800,10000,NULL);
INSERT INTO "tax_rule_row" VALUES('01a2b651-30b0-7404-92da-3a5ae865b228','REDUCED_NEWSPAPER','LOCAL',0,NULL,NULL,NULL,NULL,176,10000,NULL);
INSERT INTO "tax_rule_row" VALUES('01a2b651-30b0-7404-92da-3a5ae865b228','REDUCED_NEWSPAPER','NATIONAL',0,NULL,NULL,NULL,NULL,624,10000,NULL);
INSERT INTO "tax_rule_row" VALUES('01a2b651-30b0-7404-92da-3a5ae865b228','REDUCED_NEWSPAPER','TOTAL',0,NULL,NULL,NULL,NULL,800,10000,NULL);
INSERT INTO "tax_rule_row" VALUES('01a2b651-30b0-7404-92da-3a5ae865b228','STANDARD','LOCAL',0,NULL,NULL,NULL,NULL,220,10000,NULL);
INSERT INTO "tax_rule_row" VALUES('01a2b651-30b0-7404-92da-3a5ae865b228','STANDARD','NATIONAL',0,NULL,NULL,NULL,NULL,780,10000,NULL);
INSERT INTO "tax_rule_row" VALUES('01a2b651-30b0-7404-92da-3a5ae865b228','STANDARD','TOTAL',0,NULL,NULL,NULL,NULL,1000,10000,NULL);
INSERT INTO "tax_rule_row" VALUES('01a2b651-30b4-758c-af59-def9957b67c7','','',0,NULL,NULL,NULL,NULL,80,100,NULL);
INSERT INTO "tax_rule_row" VALUES('01a2b651-30b7-726a-a533-4ee2243bc8a5','','',0,NULL,NULL,NULL,NULL,70,100,NULL);
INSERT INTO "tax_rule_row" VALUES('01a2b651-30b8-734d-935e-cdf605edf579','','',0,NULL,NULL,NULL,NULL,50,100,NULL);
INSERT INTO "tax_rule_row" VALUES('01a2b651-30ba-76f6-9b33-a713fa9700b4','','',0,NULL,NULL,NULL,NULL,30,100,NULL);
INSERT INTO "tax_rule_row" VALUES('01a2b651-30bb-7497-9fd8-c20b42708f5f','','',0,NULL,NULL,NULL,NULL,0,100,NULL);
INSERT INTO "tax_rule_row" VALUES('01a2b651-30be-72f4-b97b-4b8c04099be7','TWENTY_PERCENT','',0,NULL,NULL,NULL,NULL,80,100,NULL);
INSERT INTO "tax_rule_row" VALUES('01a2b651-30bf-77b5-b171-331b30b1db52','THIRTY_PERCENT','',0,NULL,NULL,NULL,NULL,70,100,NULL);
INSERT INTO "tax_rule_row" VALUES('01a2b651-30c1-7189-88f0-29064f52cbed','MAJOR_TYPE_CONDITION','',0,NULL,NULL,NULL,NULL,75,100,NULL);
INSERT INTO "tax_rule_row" VALUES('01a2b651-30c1-7189-88f0-29064f52cbed','TYPE_1','',0,NULL,NULL,NULL,NULL,90,100,NULL);
INSERT INTO "tax_rule_row" VALUES('01a2b651-30c1-7189-88f0-29064f52cbed','TYPE_2','',0,NULL,NULL,NULL,NULL,80,100,NULL);
INSERT INTO "tax_rule_row" VALUES('01a2b651-30c1-7189-88f0-29064f52cbed','TYPE_3','',0,NULL,NULL,NULL,NULL,70,100,NULL);
INSERT INTO "tax_rule_row" VALUES('01a2b651-30c1-7189-88f0-29064f52cbed','TYPE_4','',0,NULL,NULL,NULL,NULL,60,100,NULL);
INSERT INTO "tax_rule_row" VALUES('01a2b651-30c1-7189-88f0-29064f52cbed','TYPE_5','',0,NULL,NULL,NULL,NULL,50,100,NULL);
INSERT INTO "tax_rule_row" VALUES('01a2b651-30c1-7189-88f0-29064f52cbed','TYPE_6','',0,NULL,NULL,NULL,NULL,40,100,NULL);
CREATE TABLE tax_rule_set (
	id TEXT NOT NULL, 
	rule_code TEXT NOT NULL, 
	valid_from TEXT NOT NULL, 
	valid_to TEXT NOT NULL, 
	source_title TEXT NOT NULL, 
	source_url TEXT NOT NULL, 
	CONSTRAINT pk_tax_rule_set PRIMARY KEY (id), 
	CONSTRAINT ck_tax_rule_set_ck_tax_rule_set_period CHECK (valid_from <= valid_to), 
	CONSTRAINT ck_tax_rule_set_ck_tax_rule_set_valid_from CHECK (valid_from IS date(valid_from)), 
	CONSTRAINT ck_tax_rule_set_ck_tax_rule_set_valid_to CHECK (valid_to IS date(valid_to)), 
	CONSTRAINT fk_tax_rule_set_rule_code FOREIGN KEY(rule_code) REFERENCES tax_rule (code), 
	CONSTRAINT uq_tax_rule_set_start UNIQUE (rule_code, valid_from)
)
 STRICT

;
INSERT INTO "tax_rule_set" VALUES('01a2b651-30a8-757d-aa2f-6cc318514e14','consumption_tax_rate','2019-10-01','2027-03-31','国税庁 No.6102','https://www.nta.go.jp/taxes/shiraberu/taxanswer/shohi/6102.htm');
INSERT INTO "tax_rule_set" VALUES('01a2b651-30ae-7411-bcc5-f4d7483e870d','consumption_tax_rate','2027-04-01','2029-03-31','国税庁 飲食料品に係る消費税率引下げに関するQ&A','https://www.nta.go.jp/taxes/shiraberu/zeimokubetsu/shohi/keigenzeiritsu/pdf/0026008-127_qa.pdf');
INSERT INTO "tax_rule_set" VALUES('01a2b651-30b0-7404-92da-3a5ae865b228','consumption_tax_rate','2029-04-01','9999-12-31','国税庁 飲食料品に係る消費税率引下げに関するQ&A','https://www.nta.go.jp/taxes/shiraberu/zeimokubetsu/shohi/keigenzeiritsu/pdf/0026008-127_qa.pdf');
INSERT INTO "tax_rule_set" VALUES('01a2b651-30b4-758c-af59-def9957b67c7','transitional_credit_ratio','2023-10-01','2026-09-30','財務省 令和8年度税制改正の解説（消費税法等の改正）','https://www.mof.go.jp/tax_policy/tax_reform/outline/fy2026/explanation/PDF/p0823-0860.pdf');
INSERT INTO "tax_rule_set" VALUES('01a2b651-30b7-726a-a533-4ee2243bc8a5','transitional_credit_ratio','2026-10-01','2028-09-30','財務省 令和8年度税制改正の解説（消費税法等の改正）','https://www.mof.go.jp/tax_policy/tax_reform/outline/fy2026/explanation/PDF/p0823-0860.pdf');
INSERT INTO "tax_rule_set" VALUES('01a2b651-30b8-734d-935e-cdf605edf579','transitional_credit_ratio','2028-10-01','2030-09-30','財務省 令和8年度税制改正の解説（消費税法等の改正）','https://www.mof.go.jp/tax_policy/tax_reform/outline/fy2026/explanation/PDF/p0823-0860.pdf');
INSERT INTO "tax_rule_set" VALUES('01a2b651-30ba-76f6-9b33-a713fa9700b4','transitional_credit_ratio','2030-10-01','2031-09-30','財務省 令和8年度税制改正の解説（消費税法等の改正）','https://www.mof.go.jp/tax_policy/tax_reform/outline/fy2026/explanation/PDF/p0823-0860.pdf');
INSERT INTO "tax_rule_set" VALUES('01a2b651-30bb-7497-9fd8-c20b42708f5f','transitional_credit_ratio','2031-10-01','9999-12-31','財務省 令和8年度税制改正の解説（消費税法等の改正）','https://www.mof.go.jp/tax_policy/tax_reform/outline/fy2026/explanation/PDF/p0823-0860.pdf');
INSERT INTO "tax_rule_set" VALUES('01a2b651-30be-72f4-b97b-4b8c04099be7','consumption_tax_special_ratio','2023-01-01','2026-12-31','国税庁 No.6101','https://www.nta.go.jp/taxes/shiraberu/taxanswer/shohi/6101.htm');
INSERT INTO "tax_rule_set" VALUES('01a2b651-30bf-77b5-b171-331b30b1db52','consumption_tax_special_ratio','2027-01-01','2028-12-31','財務省 令和8年度税制改正の解説（消費税法等の改正）','https://www.mof.go.jp/tax_policy/tax_reform/outline/fy2026/explanation/PDF/p0823-0860.pdf');
INSERT INTO "tax_rule_set" VALUES('01a2b651-30c1-7189-88f0-29064f52cbed','deemed_purchase_ratio','2025-01-01','9999-12-31','国税庁 No.6509','https://www.nta.go.jp/taxes/shiraberu/taxanswer/shohi/6509.htm');
CREATE TABLE "transaction" (
	id TEXT NOT NULL, 
	merged_into_id TEXT, 
	related_transaction_id TEXT, 
	CONSTRAINT pk_transaction PRIMARY KEY (id), 
	CONSTRAINT ck_transaction_merged_into_other CHECK (merged_into_id IS NOT id), 
	CONSTRAINT fk_transaction_merged_into_id FOREIGN KEY(merged_into_id) REFERENCES "transaction" (id), 
	CONSTRAINT fk_transaction_related_transaction_id FOREIGN KEY(related_transaction_id) REFERENCES "transaction" (id)
)
 STRICT

;
INSERT INTO "transaction" VALUES('01a2b651-31f2-72be-aeb4-35013c13037d',NULL,NULL);
INSERT INTO "transaction" VALUES('01a2b651-31f5-74d1-b7cc-a7e5eb966db6',NULL,NULL);
INSERT INTO "transaction" VALUES('01a2b651-31f7-7736-9d0e-2cfecc734c45',NULL,NULL);
INSERT INTO "transaction" VALUES('01a2b651-31f9-749f-8bf9-ac1efad7aa2c',NULL,NULL);
INSERT INTO "transaction" VALUES('01a2b651-31fb-71f4-8ee9-2ebfa298ade8',NULL,NULL);
INSERT INTO "transaction" VALUES('01a2b651-31fd-7025-9c1c-e40c871b92b1',NULL,NULL);
INSERT INTO "transaction" VALUES('01a2b651-3200-705a-beaa-62609ebdaba0',NULL,NULL);
INSERT INTO "transaction" VALUES('01a2b651-3248-7390-a9e8-15193911eb8c','01a2b651-31f9-749f-8bf9-ac1efad7aa2c',NULL);
INSERT INTO "transaction" VALUES('01a2b651-3282-72d7-b488-69855ec6e421',NULL,NULL);
INSERT INTO "transaction" VALUES('01a2b651-3284-77c0-be7a-31412217671a',NULL,NULL);
INSERT INTO "transaction" VALUES('01a2b651-3286-7459-9f68-0ec733d1b835',NULL,NULL);
INSERT INTO "transaction" VALUES('01a2b651-3288-7133-b48c-70dacdf33bd1',NULL,NULL);
CREATE TABLE transaction_link (
	id TEXT NOT NULL, 
	transaction_id TEXT NOT NULL, 
	source_line_id TEXT NOT NULL, 
	linked_at TEXT NOT NULL, 
	linked_by TEXT NOT NULL, 
	unlinked_at TEXT, 
	unlinked_by TEXT, 
	CONSTRAINT pk_transaction_link PRIMARY KEY (id), 
	CONSTRAINT ck_transaction_link_unlink_has_actor CHECK ((unlinked_at IS NULL) = (unlinked_by IS NULL)), 
	CONSTRAINT fk_transaction_link_source_line_id FOREIGN KEY(source_line_id) REFERENCES source_line (id), 
	CONSTRAINT fk_transaction_link_transaction_id FOREIGN KEY(transaction_id) REFERENCES "transaction" (id)
)
 STRICT

;
INSERT INTO "transaction_link" VALUES('01a2b651-31f3-77b6-a88f-d8be6d5663e5','01a2b651-31f2-72be-aeb4-35013c13037d','01a2b651-31f1-74ba-a6fc-8087823c385d','2026-12-27T07:05:04.243319Z','ui',NULL,NULL);
INSERT INTO "transaction_link" VALUES('01a2b651-31f5-74d1-b7cc-a7e686fb6c20','01a2b651-31f5-74d1-b7cc-a7e5eb966db6','01a2b651-31f4-7345-b268-17ec7f24b26a','2026-12-27T07:05:04.245832Z','ui',NULL,NULL);
INSERT INTO "transaction_link" VALUES('01a2b651-31f7-7736-9d0e-2cff725fc237','01a2b651-31f7-7736-9d0e-2cfecc734c45','01a2b651-31f6-7231-8d14-dc9734a5efc1','2026-12-27T07:05:04.247840Z','ui',NULL,NULL);
INSERT INTO "transaction_link" VALUES('01a2b651-31f9-749f-8bf9-ac1f1ddc4df3','01a2b651-31f9-749f-8bf9-ac1efad7aa2c','01a2b651-31f8-733e-83d2-fea9db68555f','2026-12-27T07:05:04.249788Z','ui',NULL,NULL);
INSERT INTO "transaction_link" VALUES('01a2b651-31fc-742b-8a23-1826f943539a','01a2b651-31fb-71f4-8ee9-2ebfa298ade8','01a2b651-31fa-74f9-981f-fcb30ef8ef3d','2026-12-27T07:05:04.252028Z','ui',NULL,NULL);
INSERT INTO "transaction_link" VALUES('01a2b651-31fe-7487-950a-fa29c0359f87','01a2b651-31fd-7025-9c1c-e40c871b92b1','01a2b651-31fd-7025-9c1c-e40b51344a15','2026-12-27T07:05:04.254370Z','ui',NULL,NULL);
INSERT INTO "transaction_link" VALUES('01a2b651-3200-705a-beaa-6261d4edb85f','01a2b651-3200-705a-beaa-62609ebdaba0','01a2b651-31ff-762d-acf5-d1a8d5840ab9','2026-12-27T07:05:04.256707Z','ui',NULL,NULL);
INSERT INTO "transaction_link" VALUES('01a2b651-3248-7390-a9e8-151a2cbbd9b9','01a2b651-3248-7390-a9e8-15193911eb8c','01a2b651-3247-726b-9da8-13af0a1dcb6b','2026-12-27T07:05:04.328694Z','ui',NULL,NULL);
INSERT INTO "transaction_link" VALUES('01a2b651-3282-72d7-b488-6986f9a1aaca','01a2b651-3282-72d7-b488-69855ec6e421','01a2b651-3281-7281-aa06-127a7014b27a','2026-12-27T07:05:04.386476Z','ui',NULL,NULL);
INSERT INTO "transaction_link" VALUES('01a2b651-3284-77c0-be7a-31421a6a0122','01a2b651-3284-77c0-be7a-31412217671a','01a2b651-3283-7339-af89-4248d22acd19','2026-12-27T07:05:04.388903Z','ui',NULL,NULL);
INSERT INTO "transaction_link" VALUES('01a2b651-3287-7548-b9a4-ea879dd273c9','01a2b651-3286-7459-9f68-0ec733d1b835','01a2b651-3285-7339-9dfe-8231804f5f15','2026-12-27T07:05:04.391065Z','ui',NULL,NULL);
INSERT INTO "transaction_link" VALUES('01a2b651-3289-71cf-bb18-bb501dc0887f','01a2b651-3288-7133-b48c-70dacdf33bd1','01a2b651-3287-7548-b9a4-ea88969a2ce0','2026-12-27T07:05:04.393178Z','ui',NULL,NULL);
CREATE TABLE transaction_posting (
	id TEXT NOT NULL, 
	transaction_id TEXT NOT NULL, 
	journal_entry_id TEXT NOT NULL, 
	is_entry_created INTEGER NOT NULL, 
	released_at TEXT, 
	CONSTRAINT pk_transaction_posting PRIMARY KEY (id), 
	CONSTRAINT ck_transaction_posting_is_entry_created_is_flag CHECK (is_entry_created IN (0, 1)), 
	CONSTRAINT fk_transaction_posting_journal_entry_id FOREIGN KEY(journal_entry_id) REFERENCES journal_entry (id), 
	CONSTRAINT fk_transaction_posting_transaction_id FOREIGN KEY(transaction_id) REFERENCES "transaction" (id)
)
 STRICT

;
INSERT INTO "transaction_posting" VALUES('01a2b651-32fa-7758-8cab-0a7b68367560','01a2b651-31f2-72be-aeb4-35013c13037d','01a2b651-32f5-76cd-b494-971bf6f6f17d',1,'2026-12-27T07:05:04.643585Z');
INSERT INTO "transaction_posting" VALUES('01a2b651-3391-7102-be39-d1ec4c1d1ea5','01a2b651-31f2-72be-aeb4-35013c13037d','01a2b651-338b-7389-b4cc-f6422f6a7dc8',1,NULL);
INSERT INTO "transaction_posting" VALUES('01a2b651-33c4-753b-840a-0d1413bf3f72','01a2b651-3200-705a-beaa-62609ebdaba0','01a2b651-33c0-72d0-b02b-76caee642d00',1,NULL);
INSERT INTO "transaction_posting" VALUES('01a2b651-33ee-7693-a350-72903f53b405','01a2b651-31f5-74d1-b7cc-a7e5eb966db6','01a2b651-33ea-7101-b56a-7d1a7b1edd86',1,'2026-12-27T07:05:04.797419Z');
INSERT INTO "transaction_posting" VALUES('01a2b651-346b-7660-ae59-4dda50697518','01a2b651-31f9-749f-8bf9-ac1efad7aa2c','01a2b651-3467-73af-bb19-dc021162434b',1,NULL);
CREATE INDEX ix_audit_log_table_name_row_id ON audit_log (table_name, row_id);
CREATE INDEX ix_transaction_merged_into_id ON "transaction" (merged_into_id);
CREATE INDEX ix_journal_entry_entry_date ON journal_entry (entry_date);
CREATE UNIQUE INDEX uq_transaction_posting_active_entry ON transaction_posting (journal_entry_id) WHERE released_at IS NULL;
CREATE UNIQUE INDEX uq_transaction_posting_active_transaction ON transaction_posting (transaction_id) WHERE released_at IS NULL;
CREATE INDEX ix_document_counterparty ON document (counterparty);
CREATE INDEX ix_document_transaction_date ON document (transaction_date);
CREATE UNIQUE INDEX uq_document_import_file ON document (sha256) WHERE kind = 'IMPORT_FILE';
CREATE INDEX ix_journal_line_account_code ON journal_line (account_code);
CREATE INDEX ix_journal_line_partner_id ON journal_line (partner_id);
CREATE INDEX ix_journal_line_settles_line_id ON journal_line (settles_line_id);
CREATE INDEX ix_partner_alias_partner_id ON partner_alias (partner_id);
CREATE INDEX ix_partner_invoice_registration_partner_id ON partner_invoice_registration (partner_id);
CREATE INDEX ix_source_line_counterparty_norm ON source_line (counterparty_norm);
CREATE INDEX ix_source_line_source_id_line_date ON source_line (source_id, line_date);
CREATE INDEX ix_document_link_document_id ON document_link (document_id);
CREATE UNIQUE INDEX uq_document_link_active_entry ON document_link (document_id, journal_entry_id) WHERE unlinked_at IS NULL;
CREATE INDEX ix_import_file_source_id_period_from ON import_file (source_id, period_from);
CREATE INDEX ix_transaction_link_transaction_id ON transaction_link (transaction_id);
CREATE UNIQUE INDEX uq_transaction_link_active_line ON transaction_link (source_line_id) WHERE unlinked_at IS NULL;
CREATE INDEX ix_source_line_origin_source_line_id ON source_line_origin (source_line_id);
CREATE VIEW posted_line AS SELECT l.*, e.year, e.entry_no, e.entry_date, e.kind, CASE l.side WHEN 'DEBIT' THEN l.amount ELSE -l.amount END AS signed_amount FROM journal_line l JOIN journal_entry e ON e.id = l.entry_id WHERE e.state = 'POSTED';
CREATE TRIGGER audit_log_no_update BEFORE UPDATE ON audit_log FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'audit_log_is_append_only'); END;
CREATE TRIGGER audit_log_no_delete BEFORE DELETE ON audit_log FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'audit_log_is_append_only'); END;
CREATE TRIGGER audit_log_no_replace_insert BEFORE INSERT ON audit_log FOR EACH ROW WHEN EXISTS (SELECT 1 FROM audit_log o WHERE o.rowid = NEW.rowid OR ((o.id = NEW.id))) BEGIN SELECT RAISE(ABORT, 'audit_log_already_exists'); END;
CREATE TRIGGER audit_log_no_replace_update BEFORE UPDATE ON audit_log FOR EACH ROW WHEN EXISTS (SELECT 1 FROM audit_log o WHERE o.rowid <> OLD.rowid AND ((o.id = NEW.id))) BEGIN SELECT RAISE(ABORT, 'audit_log_already_exists'); END;
CREATE TRIGGER document_no_replace_insert BEFORE INSERT ON document FOR EACH ROW WHEN EXISTS (SELECT 1 FROM document o WHERE o.rowid = NEW.rowid OR ((o.id = NEW.id) OR (o.sha256 = NEW.sha256 AND o.kind = 'IMPORT_FILE' AND NEW.kind = 'IMPORT_FILE'))) BEGIN SELECT RAISE(ABORT, 'document_already_exists'); END;
CREATE TRIGGER document_no_replace_update BEFORE UPDATE ON document FOR EACH ROW WHEN EXISTS (SELECT 1 FROM document o WHERE o.rowid <> OLD.rowid AND ((o.id = NEW.id) OR (o.sha256 = NEW.sha256 AND o.kind = 'IMPORT_FILE' AND NEW.kind = 'IMPORT_FILE'))) BEGIN SELECT RAISE(ABORT, 'document_already_exists'); END;
CREATE TRIGGER document_no_delete BEFORE DELETE ON document FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'document_is_not_deletable'); END;
CREATE TRIGGER document_fixed_columns BEFORE UPDATE ON document FOR EACH ROW WHEN NEW.id IS NOT OLD.id OR NEW.object_key IS NOT OLD.object_key OR NEW.sha256 IS NOT OLD.sha256 OR NEW.file_name IS NOT OLD.file_name OR NEW.media_type IS NOT OLD.media_type OR NEW.byte_size IS NOT OLD.byte_size OR NEW.kind IS NOT OLD.kind OR NEW.received_as IS NOT OLD.received_as OR NEW.created_at IS NOT OLD.created_at OR NEW.actor IS NOT OLD.actor BEGIN SELECT RAISE(ABORT, 'document_is_fixed'); END;
CREATE TRIGGER document_void_is_final BEFORE UPDATE ON document FOR EACH ROW WHEN OLD.voided_at IS NOT NULL BEGIN SELECT RAISE(ABORT, 'document_is_voided'); END;
CREATE TRIGGER tax_rule_set_no_overlap_insert
BEFORE INSERT ON tax_rule_set
WHEN EXISTS (
  SELECT 1 FROM tax_rule_set
  WHERE rule_code = NEW.rule_code
    AND id <> NEW.id
    AND valid_from <= NEW.valid_to
    AND NEW.valid_from <= valid_to
)
BEGIN
  SELECT RAISE(ABORT, 'tax_rule_set: overlapping period');
END;
CREATE TRIGGER tax_rule_set_no_overlap_update
BEFORE UPDATE ON tax_rule_set
WHEN EXISTS (
  SELECT 1 FROM tax_rule_set
  WHERE rule_code = NEW.rule_code
    AND id <> OLD.id
    AND valid_from <= NEW.valid_to
    AND NEW.valid_from <= valid_to
)
BEGIN
  SELECT RAISE(ABORT, 'tax_rule_set: overlapping period');
END;
CREATE TRIGGER partner_invoice_registration_overlap_insert BEFORE INSERT ON partner_invoice_registration FOR EACH ROW WHEN EXISTS (SELECT 1 FROM partner_invoice_registration o WHERE o.partner_id = NEW.partner_id AND o.id <> NEW.id AND o.valid_from <= NEW.valid_to AND NEW.valid_from <= o.valid_to) BEGIN SELECT RAISE(ABORT, 'partner_invoice_registration_overlap'); END;
CREATE TRIGGER partner_invoice_registration_overlap_update BEFORE UPDATE ON partner_invoice_registration FOR EACH ROW WHEN EXISTS (SELECT 1 FROM partner_invoice_registration o WHERE o.partner_id = NEW.partner_id AND o.id <> NEW.id AND o.valid_from <= NEW.valid_to AND NEW.valid_from <= o.valid_to) BEGIN SELECT RAISE(ABORT, 'partner_invoice_registration_overlap'); END;
CREATE TRIGGER journal_entry_starts_building BEFORE INSERT ON journal_entry FOR EACH ROW WHEN NEW.state <> 'BUILDING' BEGIN SELECT RAISE(ABORT, 'entry_must_start_building'); END;
CREATE TRIGGER journal_entry_balance BEFORE UPDATE ON journal_entry FOR EACH ROW WHEN NEW.state = 'POSTED' AND OLD.state = 'BUILDING' AND ((SELECT coalesce(sum(CASE side WHEN 'DEBIT' THEN amount ELSE -amount END), 0) FROM journal_line WHERE entry_id = NEW.id) <> 0 OR (SELECT count(*) FROM journal_line WHERE entry_id = NEW.id) < 2) BEGIN SELECT RAISE(ABORT, 'entry_is_unbalanced'); END;
CREATE TRIGGER journal_entry_date BEFORE UPDATE ON journal_entry FOR EACH ROW WHEN NEW.state = 'POSTED' AND OLD.state = 'BUILDING' AND NOT EXISTS (SELECT 1 FROM fiscal_year y WHERE y.year = NEW.year AND substr(NEW.entry_date, 1, 4) = CAST(y.year AS TEXT) AND NEW.entry_date >= y.book_start_date) BEGIN SELECT RAISE(ABORT, 'entry_date_is_out_of_year'); END;
CREATE TRIGGER journal_entry_year_open BEFORE UPDATE ON journal_entry FOR EACH ROW WHEN NEW.state = 'POSTED' AND OLD.state = 'BUILDING' AND NOT EXISTS (SELECT 1 FROM fiscal_year y WHERE y.year = NEW.year AND y.state = 'OPEN') BEGIN SELECT RAISE(ABORT, 'year_is_closed'); END;
CREATE TRIGGER journal_entry_posted_no_update BEFORE UPDATE ON journal_entry FOR EACH ROW WHEN OLD.state = 'POSTED' BEGIN SELECT RAISE(ABORT, 'posted_entry_is_fixed'); END;
CREATE TRIGGER journal_entry_posted_no_delete BEFORE DELETE ON journal_entry FOR EACH ROW WHEN OLD.state = 'POSTED' BEGIN SELECT RAISE(ABORT, 'posted_entry_is_fixed'); END;
CREATE TRIGGER journal_line_posted_no_insert BEFORE INSERT ON journal_line FOR EACH ROW WHEN (SELECT state FROM journal_entry WHERE id = NEW.entry_id) = 'POSTED' BEGIN SELECT RAISE(ABORT, 'posted_entry_is_fixed'); END;
CREATE TRIGGER journal_line_posted_no_update BEFORE UPDATE ON journal_line FOR EACH ROW WHEN (SELECT state FROM journal_entry WHERE id = NEW.entry_id) = 'POSTED' OR (SELECT state FROM journal_entry WHERE id = OLD.entry_id) = 'POSTED' BEGIN SELECT RAISE(ABORT, 'posted_entry_is_fixed'); END;
CREATE TRIGGER journal_line_posted_no_delete BEFORE DELETE ON journal_line FOR EACH ROW WHEN (SELECT state FROM journal_entry WHERE id = OLD.entry_id) = 'POSTED' BEGIN SELECT RAISE(ABORT, 'posted_entry_is_fixed'); END;
CREATE TRIGGER fiscal_year_setting_closed BEFORE UPDATE ON fiscal_year_setting FOR EACH ROW WHEN (SELECT state FROM fiscal_year WHERE year = OLD.year) = 'CLOSED' BEGIN SELECT RAISE(ABORT, 'year_is_closed'); END;
CREATE TRIGGER source_line_fixed_columns BEFORE UPDATE ON source_line FOR EACH ROW WHEN NEW.id IS NOT OLD.id OR NEW.source_id IS NOT OLD.source_id OR NEW.line_date IS NOT OLD.line_date OR NEW.direction IS NOT OLD.direction OR NEW.amount IS NOT OLD.amount OR NEW.balance_amount IS NOT OLD.balance_amount OR NEW.identity_key IS NOT OLD.identity_key OR NEW.occurrence_no IS NOT OLD.occurrence_no OR NEW.kind_code IS NOT OLD.kind_code BEGIN SELECT RAISE(ABORT, 'source_line_is_fixed'); END;
CREATE TRIGGER source_line_no_delete BEFORE DELETE ON source_line FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'source_line_is_not_deletable'); END;
CREATE TRIGGER account_fixed_columns BEFORE UPDATE ON account FOR EACH ROW WHEN NEW.code IS NOT OLD.code OR NEW.category IS NOT OLD.category OR NEW.system_role IS NOT OLD.system_role BEGIN SELECT RAISE(ABORT, 'account_is_fixed'); END;
CREATE TRIGGER account_no_delete BEFORE DELETE ON account FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'account_is_not_deletable'); END;
CREATE TRIGGER tax_category_fixed_columns BEFORE UPDATE ON tax_category FOR EACH ROW WHEN NEW.code IS NOT OLD.code OR NEW.side IS NOT OLD.side OR NEW.treatment IS NOT OLD.treatment OR NEW.rate_kind IS NOT OLD.rate_kind BEGIN SELECT RAISE(ABORT, 'tax_category_is_fixed'); END;
CREATE TRIGGER tax_category_no_delete BEFORE DELETE ON tax_category FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'tax_category_is_not_deletable'); END;
CREATE TRIGGER import_source_fixed_columns BEFORE UPDATE ON import_source FOR EACH ROW WHEN NEW.id IS NOT OLD.id OR NEW.nature IS NOT OLD.nature OR NEW.ledger_account_code IS NOT OLD.ledger_account_code OR NEW.parent_source_id IS NOT OLD.parent_source_id OR NEW.external_account_hash IS NOT OLD.external_account_hash BEGIN SELECT RAISE(ABORT, 'import_source_is_fixed'); END;
CREATE TRIGGER import_source_start_in_use BEFORE UPDATE ON import_source FOR EACH ROW WHEN NEW.booking_started_on > OLD.booking_started_on AND EXISTS (SELECT 1 FROM import_file f WHERE f.source_id = OLD.id) BEGIN SELECT RAISE(ABORT, 'import_source_is_in_use'); END;
CREATE TRIGGER import_source_no_delete BEFORE DELETE ON import_source FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'import_source_is_not_deletable'); END;
CREATE TRIGGER import_file_no_update BEFORE UPDATE ON import_file FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'import_file_is_append_only'); END;
CREATE TRIGGER import_file_no_delete BEFORE DELETE ON import_file FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'import_file_is_append_only'); END;
CREATE TRIGGER source_line_origin_no_update BEFORE UPDATE ON source_line_origin FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'source_line_origin_is_append_only'); END;
CREATE TRIGGER source_line_origin_no_delete BEFORE DELETE ON source_line_origin FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'source_line_origin_is_append_only'); END;
CREATE TRIGGER fiscal_year_event_no_update BEFORE UPDATE ON fiscal_year_event FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'fiscal_year_event_is_append_only'); END;
CREATE TRIGGER fiscal_year_event_no_delete BEFORE DELETE ON fiscal_year_event FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'fiscal_year_event_is_append_only'); END;
CREATE TRIGGER fiscal_year_fixed_columns BEFORE UPDATE ON fiscal_year FOR EACH ROW WHEN NEW.year IS NOT OLD.year BEGIN SELECT RAISE(ABORT, 'fiscal_year_is_fixed'); END;
CREATE TRIGGER fiscal_year_no_delete BEFORE DELETE ON fiscal_year FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'fiscal_year_is_not_deletable'); END;
CREATE TRIGGER fiscal_year_start_covers_entries BEFORE UPDATE ON fiscal_year FOR EACH ROW WHEN EXISTS (SELECT 1 FROM journal_entry e WHERE e.year = OLD.year AND e.entry_date < NEW.book_start_date) BEGIN SELECT RAISE(ABORT, 'entry_is_before_book_start'); END;
CREATE TRIGGER fiscal_year_setting_fixed_columns BEFORE UPDATE ON fiscal_year_setting FOR EACH ROW WHEN NEW.year IS NOT OLD.year BEGIN SELECT RAISE(ABORT, 'fiscal_year_setting_is_fixed'); END;
CREATE TRIGGER fiscal_year_setting_no_delete BEFORE DELETE ON fiscal_year_setting FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'fiscal_year_setting_is_not_deletable'); END;
CREATE TRIGGER transaction_posting_no_delete BEFORE DELETE ON transaction_posting FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'transaction_posting_is_not_deletable'); END;
CREATE TRIGGER transaction_posting_fixed_columns BEFORE UPDATE ON transaction_posting FOR EACH ROW WHEN NEW.id IS NOT OLD.id OR NEW.transaction_id IS NOT OLD.transaction_id OR NEW.journal_entry_id IS NOT OLD.journal_entry_id OR NEW.is_entry_created IS NOT OLD.is_entry_created BEGIN SELECT RAISE(ABORT, 'transaction_posting_is_fixed'); END;
CREATE TRIGGER transaction_posting_closed BEFORE UPDATE ON transaction_posting FOR EACH ROW WHEN OLD.released_at IS NOT NULL BEGIN SELECT RAISE(ABORT, 'transaction_posting_is_closed'); END;
CREATE TRIGGER transaction_link_no_delete BEFORE DELETE ON transaction_link FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'transaction_link_is_not_deletable'); END;
CREATE TRIGGER transaction_link_fixed_columns BEFORE UPDATE ON transaction_link FOR EACH ROW WHEN NEW.id IS NOT OLD.id OR NEW.transaction_id IS NOT OLD.transaction_id OR NEW.source_line_id IS NOT OLD.source_line_id OR NEW.linked_at IS NOT OLD.linked_at OR NEW.linked_by IS NOT OLD.linked_by BEGIN SELECT RAISE(ABORT, 'transaction_link_is_fixed'); END;
CREATE TRIGGER transaction_link_closed BEFORE UPDATE ON transaction_link FOR EACH ROW WHEN OLD.unlinked_at IS NOT NULL BEGIN SELECT RAISE(ABORT, 'transaction_link_is_closed'); END;
CREATE TRIGGER document_link_no_delete BEFORE DELETE ON document_link FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'document_link_is_not_deletable'); END;
CREATE TRIGGER document_link_fixed_columns BEFORE UPDATE ON document_link FOR EACH ROW WHEN NEW.id IS NOT OLD.id OR NEW.document_id IS NOT OLD.document_id OR NEW.journal_entry_id IS NOT OLD.journal_entry_id OR NEW.linked_at IS NOT OLD.linked_at OR NEW.linked_by IS NOT OLD.linked_by BEGIN SELECT RAISE(ABORT, 'document_link_is_fixed'); END;
CREATE TRIGGER document_link_closed BEFORE UPDATE ON document_link FOR EACH ROW WHEN OLD.unlinked_at IS NOT NULL BEGIN SELECT RAISE(ABORT, 'document_link_is_closed'); END;
CREATE TRIGGER transaction_no_delete BEFORE DELETE ON "transaction" FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'transaction_is_not_deletable'); END;
CREATE TRIGGER transaction_link_one_line_per_ledger BEFORE INSERT ON transaction_link FOR EACH ROW WHEN EXISTS (SELECT 1 FROM transaction_link l JOIN source_line a ON a.id = l.source_line_id JOIN source_line b ON b.id = NEW.source_line_id JOIN import_source s ON s.id = a.source_id WHERE l.transaction_id = NEW.transaction_id AND l.unlinked_at IS NULL AND s.nature = 'LEDGER' AND a.source_id = b.source_id) BEGIN SELECT RAISE(ABORT, 'transaction_has_line_of_source'); END;
CREATE TRIGGER account_no_replace_insert BEFORE INSERT ON account FOR EACH ROW WHEN EXISTS (SELECT 1 FROM account o WHERE o.rowid = NEW.rowid OR ((o.code = NEW.code) OR (o.name = NEW.name) OR (o.system_role = NEW.system_role))) BEGIN SELECT RAISE(ABORT, 'account_already_exists'); END;
CREATE TRIGGER account_no_replace_update BEFORE UPDATE ON account FOR EACH ROW WHEN EXISTS (SELECT 1 FROM account o WHERE o.rowid <> OLD.rowid AND ((o.code = NEW.code) OR (o.name = NEW.name) OR (o.system_role = NEW.system_role))) BEGIN SELECT RAISE(ABORT, 'account_already_exists'); END;
CREATE TRIGGER tax_category_no_replace_insert BEFORE INSERT ON tax_category FOR EACH ROW WHEN EXISTS (SELECT 1 FROM tax_category o WHERE o.rowid = NEW.rowid OR ((o.code = NEW.code))) BEGIN SELECT RAISE(ABORT, 'tax_category_already_exists'); END;
CREATE TRIGGER tax_category_no_replace_update BEFORE UPDATE ON tax_category FOR EACH ROW WHEN EXISTS (SELECT 1 FROM tax_category o WHERE o.rowid <> OLD.rowid AND ((o.code = NEW.code))) BEGIN SELECT RAISE(ABORT, 'tax_category_already_exists'); END;
CREATE TRIGGER fiscal_year_no_replace_insert BEFORE INSERT ON fiscal_year FOR EACH ROW WHEN EXISTS (SELECT 1 FROM fiscal_year o WHERE o.rowid = NEW.rowid OR ((o.year = NEW.year))) BEGIN SELECT RAISE(ABORT, 'fiscal_year_already_exists'); END;
CREATE TRIGGER fiscal_year_no_replace_update BEFORE UPDATE ON fiscal_year FOR EACH ROW WHEN EXISTS (SELECT 1 FROM fiscal_year o WHERE o.rowid <> OLD.rowid AND ((o.year = NEW.year))) BEGIN SELECT RAISE(ABORT, 'fiscal_year_already_exists'); END;
CREATE TRIGGER fiscal_year_event_no_replace_insert BEFORE INSERT ON fiscal_year_event FOR EACH ROW WHEN EXISTS (SELECT 1 FROM fiscal_year_event o WHERE o.rowid = NEW.rowid OR ((o.id = NEW.id))) BEGIN SELECT RAISE(ABORT, 'fiscal_year_event_already_exists'); END;
CREATE TRIGGER fiscal_year_event_no_replace_update BEFORE UPDATE ON fiscal_year_event FOR EACH ROW WHEN EXISTS (SELECT 1 FROM fiscal_year_event o WHERE o.rowid <> OLD.rowid AND ((o.id = NEW.id))) BEGIN SELECT RAISE(ABORT, 'fiscal_year_event_already_exists'); END;
CREATE TRIGGER fiscal_year_setting_no_replace_insert BEFORE INSERT ON fiscal_year_setting FOR EACH ROW WHEN EXISTS (SELECT 1 FROM fiscal_year_setting o WHERE o.rowid = NEW.rowid OR ((o.year = NEW.year))) BEGIN SELECT RAISE(ABORT, 'fiscal_year_setting_already_exists'); END;
CREATE TRIGGER fiscal_year_setting_no_replace_update BEFORE UPDATE ON fiscal_year_setting FOR EACH ROW WHEN EXISTS (SELECT 1 FROM fiscal_year_setting o WHERE o.rowid <> OLD.rowid AND ((o.year = NEW.year))) BEGIN SELECT RAISE(ABORT, 'fiscal_year_setting_already_exists'); END;
CREATE TRIGGER import_source_no_replace_insert BEFORE INSERT ON import_source FOR EACH ROW WHEN EXISTS (SELECT 1 FROM import_source o WHERE o.rowid = NEW.rowid OR ((o.id = NEW.id) OR (o.external_account_hash = NEW.external_account_hash) OR (o.ledger_account_code = NEW.ledger_account_code) OR (o.name = NEW.name))) BEGIN SELECT RAISE(ABORT, 'import_source_already_exists'); END;
CREATE TRIGGER import_source_no_replace_update BEFORE UPDATE ON import_source FOR EACH ROW WHEN EXISTS (SELECT 1 FROM import_source o WHERE o.rowid <> OLD.rowid AND ((o.id = NEW.id) OR (o.external_account_hash = NEW.external_account_hash) OR (o.ledger_account_code = NEW.ledger_account_code) OR (o.name = NEW.name))) BEGIN SELECT RAISE(ABORT, 'import_source_already_exists'); END;
CREATE TRIGGER import_file_no_replace_insert BEFORE INSERT ON import_file FOR EACH ROW WHEN EXISTS (SELECT 1 FROM import_file o WHERE o.rowid = NEW.rowid OR ((o.id = NEW.id) OR (o.document_id = NEW.document_id))) BEGIN SELECT RAISE(ABORT, 'import_file_already_exists'); END;
CREATE TRIGGER import_file_no_replace_update BEFORE UPDATE ON import_file FOR EACH ROW WHEN EXISTS (SELECT 1 FROM import_file o WHERE o.rowid <> OLD.rowid AND ((o.id = NEW.id) OR (o.document_id = NEW.document_id))) BEGIN SELECT RAISE(ABORT, 'import_file_already_exists'); END;
CREATE TRIGGER source_line_no_replace_insert BEFORE INSERT ON source_line FOR EACH ROW WHEN EXISTS (SELECT 1 FROM source_line o WHERE o.rowid = NEW.rowid OR ((o.id = NEW.id) OR (o.source_id = NEW.source_id AND o.identity_key = NEW.identity_key AND o.occurrence_no = NEW.occurrence_no))) BEGIN SELECT RAISE(ABORT, 'source_line_already_exists'); END;
CREATE TRIGGER source_line_no_replace_update BEFORE UPDATE ON source_line FOR EACH ROW WHEN EXISTS (SELECT 1 FROM source_line o WHERE o.rowid <> OLD.rowid AND ((o.id = NEW.id) OR (o.source_id = NEW.source_id AND o.identity_key = NEW.identity_key AND o.occurrence_no = NEW.occurrence_no))) BEGIN SELECT RAISE(ABORT, 'source_line_already_exists'); END;
CREATE TRIGGER source_line_origin_no_replace_insert BEFORE INSERT ON source_line_origin FOR EACH ROW WHEN EXISTS (SELECT 1 FROM source_line_origin o WHERE o.rowid = NEW.rowid OR ((o.import_file_id = NEW.import_file_id AND o.row_no = NEW.row_no))) BEGIN SELECT RAISE(ABORT, 'source_line_origin_already_exists'); END;
CREATE TRIGGER source_line_origin_no_replace_update BEFORE UPDATE ON source_line_origin FOR EACH ROW WHEN EXISTS (SELECT 1 FROM source_line_origin o WHERE o.rowid <> OLD.rowid AND ((o.import_file_id = NEW.import_file_id AND o.row_no = NEW.row_no))) BEGIN SELECT RAISE(ABORT, 'source_line_origin_already_exists'); END;
CREATE TRIGGER transaction_no_replace_insert BEFORE INSERT ON "transaction" FOR EACH ROW WHEN EXISTS (SELECT 1 FROM "transaction" o WHERE o.rowid = NEW.rowid OR ((o.id = NEW.id))) BEGIN SELECT RAISE(ABORT, 'transaction_already_exists'); END;
CREATE TRIGGER transaction_no_replace_update BEFORE UPDATE ON "transaction" FOR EACH ROW WHEN EXISTS (SELECT 1 FROM "transaction" o WHERE o.rowid <> OLD.rowid AND ((o.id = NEW.id))) BEGIN SELECT RAISE(ABORT, 'transaction_already_exists'); END;
CREATE TRIGGER transaction_link_no_replace_insert BEFORE INSERT ON transaction_link FOR EACH ROW WHEN EXISTS (SELECT 1 FROM transaction_link o WHERE o.rowid = NEW.rowid OR ((o.id = NEW.id) OR (o.source_line_id = NEW.source_line_id AND o.unlinked_at IS NULL AND NEW.unlinked_at IS NULL))) BEGIN SELECT RAISE(ABORT, 'transaction_link_already_exists'); END;
CREATE TRIGGER transaction_link_no_replace_update BEFORE UPDATE ON transaction_link FOR EACH ROW WHEN EXISTS (SELECT 1 FROM transaction_link o WHERE o.rowid <> OLD.rowid AND ((o.id = NEW.id) OR (o.source_line_id = NEW.source_line_id AND o.unlinked_at IS NULL AND NEW.unlinked_at IS NULL))) BEGIN SELECT RAISE(ABORT, 'transaction_link_already_exists'); END;
CREATE TRIGGER transaction_posting_no_replace_insert BEFORE INSERT ON transaction_posting FOR EACH ROW WHEN EXISTS (SELECT 1 FROM transaction_posting o WHERE o.rowid = NEW.rowid OR ((o.id = NEW.id) OR (o.journal_entry_id = NEW.journal_entry_id AND o.released_at IS NULL AND NEW.released_at IS NULL) OR (o.transaction_id = NEW.transaction_id AND o.released_at IS NULL AND NEW.released_at IS NULL))) BEGIN SELECT RAISE(ABORT, 'transaction_posting_already_exists'); END;
CREATE TRIGGER transaction_posting_no_replace_update BEFORE UPDATE ON transaction_posting FOR EACH ROW WHEN EXISTS (SELECT 1 FROM transaction_posting o WHERE o.rowid <> OLD.rowid AND ((o.id = NEW.id) OR (o.journal_entry_id = NEW.journal_entry_id AND o.released_at IS NULL AND NEW.released_at IS NULL) OR (o.transaction_id = NEW.transaction_id AND o.released_at IS NULL AND NEW.released_at IS NULL))) BEGIN SELECT RAISE(ABORT, 'transaction_posting_already_exists'); END;
CREATE TRIGGER journal_entry_no_replace_insert BEFORE INSERT ON journal_entry FOR EACH ROW WHEN EXISTS (SELECT 1 FROM journal_entry o WHERE o.rowid = NEW.rowid OR ((o.id = NEW.id) OR (o.corrects_entry_id = NEW.corrects_entry_id) OR (o.reverses_entry_id = NEW.reverses_entry_id) OR (o.year = NEW.year AND o.entry_no = NEW.entry_no))) BEGIN SELECT RAISE(ABORT, 'journal_entry_already_exists'); END;
CREATE TRIGGER journal_entry_no_replace_update BEFORE UPDATE ON journal_entry FOR EACH ROW WHEN EXISTS (SELECT 1 FROM journal_entry o WHERE o.rowid <> OLD.rowid AND ((o.id = NEW.id) OR (o.corrects_entry_id = NEW.corrects_entry_id) OR (o.reverses_entry_id = NEW.reverses_entry_id) OR (o.year = NEW.year AND o.entry_no = NEW.entry_no))) BEGIN SELECT RAISE(ABORT, 'journal_entry_already_exists'); END;
CREATE TRIGGER journal_line_no_replace_insert BEFORE INSERT ON journal_line FOR EACH ROW WHEN EXISTS (SELECT 1 FROM journal_line o WHERE o.rowid = NEW.rowid OR ((o.id = NEW.id) OR (o.entry_id = NEW.entry_id AND o.line_no = NEW.line_no))) BEGIN SELECT RAISE(ABORT, 'journal_line_already_exists'); END;
CREATE TRIGGER journal_line_no_replace_update BEFORE UPDATE ON journal_line FOR EACH ROW WHEN EXISTS (SELECT 1 FROM journal_line o WHERE o.rowid <> OLD.rowid AND ((o.id = NEW.id) OR (o.entry_id = NEW.entry_id AND o.line_no = NEW.line_no))) BEGIN SELECT RAISE(ABORT, 'journal_line_already_exists'); END;
CREATE TRIGGER document_link_no_replace_insert BEFORE INSERT ON document_link FOR EACH ROW WHEN EXISTS (SELECT 1 FROM document_link o WHERE o.rowid = NEW.rowid OR ((o.id = NEW.id) OR (o.document_id = NEW.document_id AND o.journal_entry_id = NEW.journal_entry_id AND o.unlinked_at IS NULL AND NEW.unlinked_at IS NULL))) BEGIN SELECT RAISE(ABORT, 'document_link_already_exists'); END;
CREATE TRIGGER document_link_no_replace_update BEFORE UPDATE ON document_link FOR EACH ROW WHEN EXISTS (SELECT 1 FROM document_link o WHERE o.rowid <> OLD.rowid AND ((o.id = NEW.id) OR (o.document_id = NEW.document_id AND o.journal_entry_id = NEW.journal_entry_id AND o.unlinked_at IS NULL AND NEW.unlinked_at IS NULL))) BEGIN SELECT RAISE(ABORT, 'document_link_already_exists'); END;
COMMIT;
