-- Run as schema owner after migration. Create clinic_app LOGIN with a unique
-- password interactively using psql \password clinic_app (never put it in Git).
-- Assumes database minhduc and runtime role clinic_app already exist.
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT CONNECT ON DATABASE minhduc TO clinic_app;
GRANT USAGE ON SCHEMA public TO clinic_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO clinic_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO clinic_app;
REVOKE UPDATE, DELETE, TRUNCATE ON audit_log FROM clinic_app;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON schema_migrations FROM clinic_app;
-- Reapply after each schema migration; application role must NOT own the tables
-- and must not be superuser, CREATEDB, CREATEROLE or BYPASSRLS.
-- v0.5: append-only evidence. Apply after owner migration version 3.
REVOKE UPDATE, DELETE, TRUNCATE ON clinical_revisions, nursing_notes,
 nursing_executions, nursing_task_cancellations, charge_price_history,
 charge_credits, controlled_ledger, controlled_approvals,
 prescription_cancellations, visit_cancellations, adjustment_reversals FROM clinic_app;

REVOKE UPDATE, DELETE, TRUNCATE ON order_authorizations, charge_sources,
 dispensation_items, dispensations, payments, charges, stock_movements,
 charge_voids, visit_closures, medicine_units FROM clinic_app;
REVOKE UPDATE, DELETE, TRUNCATE ON manual_charge_prices FROM clinic_app;

-- S1a: only after owner migration 12 (legacy upgrade checks may apply v4).
DO $$ BEGIN
 IF to_regclass('public.prescription_outbox') IS NOT NULL THEN
  REVOKE TRUNCATE ON clinical_prescriptions, clinical_prescription_items,
   lab_reports, lab_results, prescription_outbox FROM clinic_app;
  REVOKE DELETE, UPDATE ON prescription_outbox FROM clinic_app;
  GRANT UPDATE(status) ON prescription_outbox TO clinic_app;
  REVOKE UPDATE ON clinical_prescription_items FROM clinic_app;
  -- Also remove pre-existing column-level grants (table REVOKE alone is insufficient).
  EXECUTE (SELECT 'REVOKE UPDATE ('||string_agg(quote_ident(attname),',')||') ON clinical_prescription_items FROM clinic_app'
           FROM pg_attribute WHERE attrelid='clinical_prescription_items'::regclass AND attnum>0 AND NOT attisdropped);
  -- Restore uses pg_restore --no-acl: re-establish private trigger ACLs.
  REVOKE ALL ON FUNCTION
    s1_prescription_guard(), s1_prescription_item_guard(), s1_lab_guard(),
    s1_lab_result_guard(), s1_outbox_guard() FROM PUBLIC;
 END IF;
END $$;

-- S1b text-result content is append-only; approval may only fill its snapshot.
DO $$ BEGIN
 IF to_regclass('public.order_result_versions') IS NOT NULL THEN
  -- Restore omits ACLs: match migration 14's private trigger function ACL.
  REVOKE ALL ON FUNCTION s1_text_result_guard() FROM PUBLIC;
  REVOKE UPDATE, DELETE, TRUNCATE ON order_result_versions FROM clinic_app;
  GRANT UPDATE(approved_by,approved_at,snapshot) ON order_result_versions TO clinic_app;
 END IF;
END $$;

-- S2c: bản ký bất biến, chỉ thêm bản ký mới.
DO $$ BEGIN
 IF to_regclass('public.document_signatures') IS NOT NULL THEN
  REVOKE UPDATE, DELETE, TRUNCATE ON document_signatures FROM clinic_app;
  EXECUTE (SELECT 'REVOKE UPDATE ('||string_agg(quote_ident(attname),',')||') ON document_signatures FROM clinic_app'
           FROM pg_attribute WHERE attrelid='document_signatures'::regclass AND attnum>0 AND NOT attisdropped);
 END IF;
END $$;

-- S2d: preserve imaging history and private trigger ACLs after restore.
DO $$ BEGIN
 IF to_regclass('public.imaging_reports') IS NOT NULL THEN
  REVOKE DELETE, TRUNCATE ON imaging_reports FROM clinic_app;
  REVOKE TRUNCATE ON imaging_images, imaging_templates FROM clinic_app;
  REVOKE ALL ON FUNCTION s2d_report_guard(), s2d_image_guard() FROM PUBLIC;
 END IF;
END $$;

-- S2e-3a: giữ lịch sử kết thúc lượt và áp lại ACL sau khôi phục.
DO $$ BEGIN
 IF to_regclass('public.visit_settlements') IS NOT NULL THEN
  REVOKE UPDATE, DELETE, TRUNCATE ON visit_settlements, visit_settlement_reopens FROM clinic_app;
  REVOKE INSERT, UPDATE, DELETE ON active_visit_settlements FROM clinic_app;
  REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON legacy_completed_visits FROM clinic_app;
  REVOKE ALL ON FUNCTION visit_settlement_immutable() FROM PUBLIC;
 END IF;
END $$;

-- K1: giữ nguyên đơn giá và chỉ định đã chốt khi tiếp nhận.
DO $$ BEGIN
 IF to_regclass('public.ksk_admissions') IS NOT NULL THEN
  REVOKE UPDATE, DELETE, TRUNCATE ON ksk_admissions, ksk_orders FROM clinic_app;
  REVOKE UPDATE, TRUNCATE ON ksk_members FROM clinic_app;
 END IF;
END $$;

-- K2: ảnh và nội dung đã ký là chứng cứ chỉ được thêm mới.
DO $$ BEGIN
 IF to_regclass('public.ksk_m03_records') IS NOT NULL THEN
  REVOKE DELETE, TRUNCATE ON ksk_m03_records, ksk_m03_sections FROM clinic_app;
  REVOKE UPDATE, DELETE, TRUNCATE ON ksk_m03_signatures FROM clinic_app;
  EXECUTE (SELECT 'REVOKE UPDATE ('||string_agg(quote_ident(attname),',')||') ON ksk_m03_signatures FROM clinic_app'
           FROM pg_attribute WHERE attrelid='ksk_m03_signatures'::regclass AND attnum>0 AND NOT attisdropped);
  REVOKE INSERT, DELETE, TRUNCATE ON ksk_m03_settings FROM clinic_app;
 END IF;
END $$;

-- K3b: phiếu chuyển khoản và chứng từ hủy chỉ được thêm mới.
DO $$ BEGIN
 IF to_regclass('public.ksk_transfer_receipts') IS NOT NULL THEN
  REVOKE UPDATE, DELETE, TRUNCATE ON ksk_transfer_receipts, ksk_transfer_voids FROM clinic_app;
  REVOKE DELETE, TRUNCATE ON ksk_settlements FROM clinic_app;
  REVOKE INSERT, UPDATE, DELETE ON active_ksk_transfers FROM clinic_app;
 END IF;
END $$;
