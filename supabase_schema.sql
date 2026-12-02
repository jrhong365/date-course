-- =====================================================================
-- Date Navigation (데이트 내비게이션) - Supabase PostgreSQL Schema
-- Supabase 대시보드 > SQL Editor에 아래 전체 내용을 복사해 실행하세요.
-- =====================================================================

-- 1. 생성·저장·공유된 데이트 코스 테이블
CREATE TABLE IF NOT EXISTS public.saved_courses (
  course_id   TEXT PRIMARY KEY,
  title       TEXT NOT NULL,
  sido        TEXT NOT NULL,
  sigungu     TEXT DEFAULT '',
  time_slot   TEXT DEFAULT '종일',
  concept     TEXT DEFAULT '힐링',
  companion   TEXT DEFAULT '커플',
  course_json JSONB NOT NULL,
  is_saved    BOOLEAN DEFAULT FALSE,
  share_count INTEGER DEFAULT 0,
  created_at  TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_saved_courses_saved_created
  ON public.saved_courses (is_saved, created_at DESC);

-- 2. 사용자 만족도 평가 및 피드백 태그 테이블
CREATE TABLE IF NOT EXISTS public.feedback (
  id          BIGSERIAL PRIMARY KEY,
  course_id   TEXT DEFAULT '',
  rating      INTEGER NOT NULL CHECK (rating BETWEEN 1 AND 5),
  tags        TEXT DEFAULT '',
  comment     TEXT DEFAULT '',
  sido        TEXT DEFAULT '',
  sigungu     TEXT DEFAULT '',
  concept     TEXT DEFAULT '',
  created_at  TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_feedback_created
  ON public.feedback (created_at DESC);

-- 3. 핵심 지표(KPI) 이벤트 로그 테이블
CREATE TABLE IF NOT EXISTS public.metrics_events (
  id          BIGSERIAL PRIMARY KEY,
  event_type  TEXT NOT NULL,
  meta        TEXT DEFAULT '',
  created_at  TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_metrics_events_type
  ON public.metrics_events (event_type);

-- 4. 외부 공공 API 호출 로그 테이블
CREATE TABLE IF NOT EXISTS public.api_logs (
  id          BIGSERIAL PRIMARY KEY,
  provider    TEXT NOT NULL,
  endpoint    TEXT NOT NULL,
  status      TEXT NOT NULL,
  item_count  INTEGER DEFAULT 0,
  elapsed_ms  INTEGER DEFAULT 0,
  message     TEXT DEFAULT '',
  created_at  TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_api_logs_created
  ON public.api_logs (created_at DESC);

-- 5. 앱 설정 테이블 (선택: 공공 API 키 저장)
CREATE TABLE IF NOT EXISTS public.app_settings (
  key         TEXT PRIMARY KEY,
  value       TEXT DEFAULT '',
  updated_at  TIMESTAMPTZ DEFAULT NOW()
);

-- =====================================================================
-- Row Level Security (RLS) & API 권한 설정
-- 비로그인 사용자도 코스 생성·저장·공유 링크 조회·평가가 가능하도록 정책 허용
-- =====================================================================
GRANT USAGE ON SCHEMA public TO anon, authenticated;
GRANT ALL ON ALL TABLES IN SCHEMA public TO anon, authenticated;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO anon, authenticated;

ALTER TABLE public.saved_courses ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.feedback ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.metrics_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.api_logs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.app_settings ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "public_all_saved_courses" ON public.saved_courses;
CREATE POLICY "public_all_saved_courses"
  ON public.saved_courses FOR ALL USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS "public_all_feedback" ON public.feedback;
CREATE POLICY "public_all_feedback"
  ON public.feedback FOR ALL USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS "public_all_metrics_events" ON public.metrics_events;
CREATE POLICY "public_all_metrics_events"
  ON public.metrics_events FOR ALL USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS "public_all_api_logs" ON public.api_logs;
CREATE POLICY "public_all_api_logs"
  ON public.api_logs FOR ALL USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS "public_all_app_settings" ON public.app_settings;
CREATE POLICY "public_all_app_settings"
  ON public.app_settings FOR ALL USING (true) WITH CHECK (true);
