# 데이트 내비게이션 (Date Navigation)

> **목적지만 입력하면 1분 만에 완성되는 공공데이터 기반 맞춤형 데이트 코스 큐레이션 서비스**  
> Backend(Python Serverless) + Database(**Supabase PostgreSQL**) + 외부 공공 API 3종 + **Vercel** 라이브 배포

---

## 체크리스트 충족 현황

- **개발 툴 활용**: Antigravity AI 개발 도구 기반 설계·구현
- **Backend 구성**: `backend_router.py` + `api/index.py`(Vercel Python Serverless) / `app.py`(로컬 개발 서버)
- **Database 구성**: `db_store.py` + `supabase_schema.sql` (**Supabase PostgreSQL REST API** 연동 — 코스 저장·공유·만족도 평가·KPI·API 로그 영구 저장, 로컬 실행 시 SQLite 자동 폴백)
- **외부 API 반영**:
  1. **서울 열린데이터 광장 문화행사정보 Open API** (`openapi.seoul.go.kr`, 기본 `sample` 키로 즉시 동작)
  2. **Open-Meteo 실시간 기상 API** (`api.open-meteo.com`, 키 불필요, 우천 시 실내 코스 가산점)
  3. **한국관광공사 TourAPI 4.0** (`apis.data.go.kr`, 선택 키 입력 시 전국 실시간 축제·전시·맛집 조합)
- **배포 URL 확보**: `vercel.json` + `public/` + `api/index.py` 구성 완료 (GitHub 연동 원클릭 Vercel 배포)

---

## 주요 구현 기능 (기획서 IA 8대 메뉴 & 예외 처리 완비)

1. **시작 화면 (홈 · 랜딩)**: 서비스 가치 제안, 전국 17개 시/도 정제 공공데이터 및 Supabase DB 현황, 5종 인기 코스 1클릭 체험
2. **조건 입력 (태그 기반)**: 전국 17개 시/도 · 209개 시/군/구 태그/검색, 시간대(오전/오후/종일/저녁), 컨셉(힐링/맛집/문화/감성/액티비티), 동행자(커플/부부/친구/가족)
3. **코스 자동 생성 & 동선 최적화**: 실존 검증 공공 장소 + 정제 공공데이터 + 실시간 공공 API 자동 조합 및 구간별 도보/대중교통 동선 계산
4. **코스 결과 화면**: 시간대별 타임라인 + 인터랙티브 **동선 뷰(SVG) / 실제 지도(Leaflet)** 전환
5. **장소 교체 / 편집**: 장소별 `[마음에 드나요? 예 / 아니오]` 인터랙션 + **예외 처리(1km 내 대안 부족 시 3km 반경 자동 확장 및 다른 카테고리 인기 장소 제안)**
6. **예약 연동**: 공식 URL/전화/네이버 예약·지도 연결 + **예외 처리(예약 링크 미등록·만료 시 ‘정보 업데이트 중’ 안내 및 공공데이터 최신 정보 재확인)**
7. **저장 · 공유**: 내 일정함(Supabase 영구 저장), **비로그인 웹 공유 링크(`/?share=<course_id>`)**, 카카오톡용 일정 텍스트 복사
8. **만족도 평가 & 핵심 지표 대시보드**: 별점 + 피드백 태그 수집 및 실시간 KPI 시각화

---

## 실행 및 배포 방법

### 1. 로컬 실행 (외부 패키지 설치 불필요)
```bash
python3 app.py
# 브라우저에서 http://127.0.0.1:8080 접속
```

### 2. Supabase 데이터베이스 연결
1. [Supabase](https://supabase.com)에서 새 프로젝트 생성
2. 좌측 **SQL Editor**에서 [`supabase_schema.sql`](./supabase_schema.sql) 전체 실행
3. **Project Settings → API**에서 `Project URL`과 `anon public key` 복사

### 3. Vercel 라이브 배포
1. [Vercel](https://vercel.com)에서 이 GitHub 저장소(`jrhong365/date-course`) Import
2. **Environment Variables**에 아래 2개 추가:
   - `SUPABASE_URL` = Supabase Project URL
   - `SUPABASE_ANON_KEY` = Supabase anon public key
3. **Deploy** 클릭 → 즉시 라이브 배포 URL 발급 완료!
