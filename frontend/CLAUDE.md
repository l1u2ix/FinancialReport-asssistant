# CLAUDE.md — Frontend Development Guide

## Project Context

企业级"财报/研报"深度分析中台 — 前端 Web UI（React 18 + TypeScript 5.6 + Vite 6 + Ant Design 5.22）

## Reference Documents (read first before any development)

| Priority | Document | Path |
|----------|----------|------|
| ★★★ | Frontend Outline Design (HLD) | `D:\FinancialReport-Assistant\前端概要设计文档.md` |
| ★★★ | Frontend Detailed Design (LLD) | `D:\FinancialReport-Assistant\前端详细设计文档.md` |
| ★★★ | Backend API Routes (authority) | `D:\FinancialReport-Assistant\src\api\routes\*.py` |
| ★★★ | Orchestration Prompt | `D:\FinancialReport-Assistant\前端开发Agent Prompt.md` |
| ★★☆ | Backend Schemas | `D:\FinancialReport-Assistant\src\schemas\api_schemas.py` |

## Critical Rules

1. **Backend is the authority**: When frontend design docs conflict with actual backend code, adapt the frontend to match the backend.
2. **Follow the LLD exactly**: Component Props, Store interfaces, and function signatures must match the detailed design document.
3. **No invention**: Do not add features, components, or libraries not defined in the design documents.
4. **Type safety**: No `any` types except at API boundaries with explanatory comments.
5. **Chinese comments**: Key logic and backend-adaptation code must have Chinese comments.

## Key Backend API Differences (vs Frontend Design Docs)

| Item | Design Doc Says | Actual Backend | Action |
|------|----------------|----------------|--------|
| ID fields | `id` | `doc_id`, `project_id`, `session_id` | Use backend naming |
| Progress field | `progress` | `progress_pct` | Use `progress_pct` |
| Task ID field | `task_id` | `task_chain_id` | Use `task_chain_id` |
| Login response | includes `user` object | no user field (in JWT) | Parse JWT payload |
| Create project | `{name, description}` | `{name}` only | Send `{name}` only |
| Project update | PUT endpoint exists | No PUT endpoint | Mark as "待后端支持" |
| Members API | CRUD endpoints exist | No members endpoints | Mark as "待后端支持" |
| Health response | `{status, components: {...}, resources: {...}}` | `{overall, components: [{name, healthy, latency_ms, detail}], ...}` | Use backend structure |

## Module Dependency Order

```
Phase 0: types/ + utils/           (no deps)
Phase 1: services/ + api/          (depends on types)
Phase 2: stores/                   (depends on types + services)
Phase 3: hooks/                    (depends on types + stores)
Phase 4: layouts/ + router/        (depends on stores)
Phase 5: components/ + pages/      (depends on all above, modules are parallel)
Phase 6: App.tsx + main.tsx        (depends on all above)
Phase 7: integration tests + audit
```

## Tech Stack

- React 18.3, TypeScript 5.6, Vite 6.0
- Ant Design 5.22, Tailwind CSS 3.4
- Zustand 5.0, React Router 6.28
- Axios 1.7, pdfjs-dist 4.8
- Vitest 2.1 + Testing Library 16

## Commands

```bash
npm run dev       # Start dev server (port 5173)
npm run build     # TypeScript check + Vite build
npx vitest run    # Run all tests
npx vitest run tests/<file>  # Run specific test file
npx tsc --noEmit  # Type check only
```
