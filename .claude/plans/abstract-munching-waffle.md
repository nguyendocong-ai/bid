# Kế hoạch: Kiểm thử Full Frontend Hệ thống QH (Không Playwright / Không Selenium / Không Screenshot)

## Context

Hệ thống frontend là **Next.js 16 App Router + React 19 + TypeScript**, gồm 8 module lớn (Auth, Exam, LMS, Library, Dashboard, Admin, AI Attendance, Student View). Hiện tại **không có test nào** — hoàn toàn greenfield.

Yêu cầu: Test đầy đủ hành vi người dùng mà **không dùng Playwright, không dùng Selenium, không chụp screenshot**.

---

## Phương án được chọn: Vitest + RTL + MSW

### Stack công cụ

| Công cụ | Vai trò |
|---|---|
| **Vitest** | Test runner (thay Jest — native ESM, nhanh hơn 3-5×, tự đọc tsconfig paths) |
| **@testing-library/react** | Render component, query theo vai trò (role, label, text) |
| **@testing-library/user-event v14** | Mô phỏng hành vi người dùng thực (click, type, keyboard) |
| **MSW v2 (Mock Service Worker)** | Mock HTTP tại tầng `fetch` — giống browser thật nhất |
| **@testing-library/jest-dom** | Custom matchers (`.toBeVisible`, `.toHaveValue`, `.toBeDisabled`) |
| **jest-axe** | Kiểm tra accessibility tự động |
| **@vitest/coverage-v8** | Coverage report — không cần Istanbul transform |
| **happy-dom** | DOM environment (nhanh hơn jsdom) |

### Tại sao không cần Playwright/Selenium?

- **RTL + user-event** mô phỏng đúng DOM interaction: focus, hover, keyboard navigation, tab order
- **MSW** intercept fetch/XHR tại network layer — test toàn bộ API flow mà không cần browser thật
- **Zustand + React Query** đều có thể test trực tiếp qua store/hook isolation
- **Không cần visual regression**: dùng aria-role assertions, text content, và structural DOM checks

---

## Kiến trúc test

### 3 tầng test

```
┌─────────────────────────────────────────────────────┐
│  INTEGRATION TESTS (nhiều nhất — ~60%)               │
│  Render page/feature với MSW mock → test user flows  │
│  File: features/*/tests/*, app/**/page.test.tsx       │
├─────────────────────────────────────────────────────┤
│  COMPONENT TESTS (~30%)                               │
│  Render component đơn lẻ, test props/state/callbacks  │
│  File: components/**/__tests__/*.test.tsx             │
├─────────────────────────────────────────────────────┤
│  UNIT TESTS (~10%)                                    │
│  Hooks, stores, utilities, API helpers               │
│  File: */hooks/*.test.ts, stores/*.test.ts            │
└─────────────────────────────────────────────────────┘
```

### Cấu trúc thư mục test

```
frontend/src/
├── test/
│   ├── setup.ts              # jest-dom, MSW server lifecycle
│   ├── utils.tsx             # renderWithProviders (QueryClient + mock session)
│   ├── server.ts             # MSW server instance
│   └── handlers/             # MSW request handlers per module
│       ├── auth.handlers.ts
│       ├── exam.handlers.ts
│       ├── lms.handlers.ts
│       ├── library.handlers.ts
│       └── ...
├── components/
│   ├── patterns/crud-page/__tests__/CrudPage.test.tsx
│   ├── patterns/data-table/__tests__/DataTable.test.tsx
│   ├── composite/confirm-dialog/__tests__/ConfirmDialog.test.tsx
│   └── ...
└── features/
    ├── auth/__tests__/LoginForm.test.tsx
    ├── exam/__tests__/ExamList.test.tsx
    ├── lms/__tests__/ClassList.test.tsx
    └── ...
```

---

## Cấu hình cần tạo

### File: `frontend/vitest.config.ts`
```typescript
import { defineConfig } from 'vitest/config'
import react from '@vitejs/plugin-react'
import tsconfigPaths from 'vite-tsconfig-paths'

export default defineConfig({
  plugins: [react(), tsconfigPaths()],
  test: {
    environment: 'happy-dom',
    globals: true,
    setupFiles: ['./src/test/setup.ts'],
    coverage: {
      provider: 'v8',
      reporter: ['text', 'html', 'lcov'],
      include: ['src/**/*.{ts,tsx}'],
      exclude: ['src/app/**/*.tsx', 'src/test/**'],
      thresholds: { lines: 70, functions: 70, branches: 60 },
    },
  },
})
```

### File: `frontend/src/test/setup.ts`
```typescript
import '@testing-library/jest-dom'
import { server } from './server'
import { beforeAll, afterEach, afterAll } from 'vitest'

beforeAll(() => server.listen({ onUnhandledRequest: 'warn' }))
afterEach(() => server.resetHandlers())
afterAll(() => server.close())
```

### File: `frontend/src/test/utils.tsx`
```typescript
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, type RenderOptions } from '@testing-library/react'
import { type ReactNode } from 'react'

// Mock next/navigation
vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useParams: () => ({}),
  useSearchParams: () => new URLSearchParams(),
  usePathname: () => '/',
}))

export function renderWithProviders(
  ui: ReactNode,
  options?: Omit<RenderOptions, 'wrapper'>,
) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return render(
    <QueryClientProvider client={queryClient}>{ui}</QueryClientProvider>,
    options,
  )
}

export * from '@testing-library/react'
```

### Packages cần cài
```bash
cd frontend && npm install -D \
  vitest @vitest/coverage-v8 \
  @vitejs/plugin-react vite-tsconfig-paths \
  @testing-library/react @testing-library/user-event @testing-library/jest-dom \
  msw \
  jest-axe \
  happy-dom
```

---

## Phạm vi test theo module

### Đã có tài liệu test spec (docs/test_v1/)
| File | Module | Dung lượng |
|------|--------|-----------|
| `00_shared_components.md` | CrudPage, DataTable, FormField, ConfirmDialog, SearchBar... | 51KB |
| `01_auth_dashboard.md` | Login, SSO, Dashboard, StatGrid, ChartCard | 40KB |
| `04_lms_classes_content.md` | LMS Classes, Content, Assignments, Teacher view | 90KB |
| `07_admin.md` | Users, Roles, Permissions, System settings | 58KB |
| `08_ai_attendance.md` | Face enrollment, Attendance session, Reports | 81KB |

### Còn cần viết spec (agents trước bị lỗi Write do content quá lớn)
| File cần tạo | Module |
|---|---|
| `02_exam_question_bank.md` | Exam CRUD, Question Bank (MCQ/Essay/ParentChild) |
| `03_exam_sessions_room.md` | Exam Sessions, Exam Room (timer, answer, submit) |
| `05_lms_discussions_results.md` | Discussions, Student results, Grading |
| `06_library.md` | Books, Borrowing, Returns, Members, Orders |

---

## Patterns test quan trọng

### 1. Test CRUD flow đầy đủ
```typescript
it('creates new exam → row appears in table', async () => {
  server.use(
    http.post('/api/exam/exams', () => HttpResponse.json({ id: 'new-1', title: 'Test' })),
    http.get('/api/exam/exams', () => HttpResponse.json([{ id: 'new-1', title: 'Test' }])),
  )
  const user = userEvent.setup()
  renderWithProviders(<ExamListPage />)

  await user.click(screen.getByRole('button', { name: /thêm mới/i }))
  await user.type(screen.getByLabelText(/tên đề thi/i), 'Test Exam')
  await user.click(screen.getByRole('button', { name: /lưu/i }))

  await waitFor(() => expect(screen.getByText('Test Exam')).toBeInTheDocument())
})
```

### 2. Test form validation
```typescript
it('shows validation errors on empty submit', async () => {
  const user = userEvent.setup()
  renderWithProviders(<BookForm />)

  await user.click(screen.getByRole('button', { name: /lưu/i }))

  expect(screen.getByText(/tên sách là bắt buộc/i)).toBeInTheDocument()
  expect(screen.getByText(/tác giả là bắt buộc/i)).toBeInTheDocument()
})
```

### 3. Test ConfirmDialog trước khi xóa
```typescript
it('delete requires confirmation', async () => {
  const user = userEvent.setup()
  renderWithProviders(<ExamListPage />)

  await user.click(screen.getAllByRole('button', { name: /xóa/i })[0])
  expect(screen.getByRole('dialog', { name: /xác nhận/i })).toBeInTheDocument()

  const deleteFn = vi.fn()
  server.use(http.delete('/api/exam/exams/1', deleteFn))
  await user.click(screen.getByRole('button', { name: /xác nhận/i }))

  await waitFor(() => expect(deleteFn).toHaveBeenCalledOnce())
})
```

### 4. Test Zustand store trực tiếp
```typescript
it('auth store sets user on login', () => {
  const { setUser, user } = useAuthStore.getState()
  setUser({ id: '1', name: 'Admin', role: 'admin' })
  expect(useAuthStore.getState().user?.role).toBe('admin')
})
```

### 5. Test accessibility
```typescript
it('login form passes axe audit', async () => {
  const { container } = renderWithProviders(<LoginForm />)
  const results = await axe(container)
  expect(results).toHaveNoViolations()
})
```

---

## Cách chạy test

```bash
# Chạy tất cả
cd frontend && npx vitest

# Watch mode (dev)
npx vitest --watch

# Coverage report
npx vitest --coverage

# Chạy một module
npx vitest src/features/exam

# CI
npx vitest run --reporter=junit --outputFile=test-results.xml
```

---

## Files cần tạo/sửa

### Tạo mới
- `frontend/vitest.config.ts`
- `frontend/src/test/setup.ts`
- `frontend/src/test/utils.tsx`
- `frontend/src/test/server.ts`
- `frontend/src/test/handlers/` (1 file per module)
- Test files theo spec trong `docs/test_v1/`

### Sửa
- `frontend/package.json` — thêm `"test": "vitest run"` script và dev dependencies

### Ghi chú về agent sinh test spec
Các agent trước bị lỗi vì nội dung mỗi file > 32K tokens. Giải pháp: mỗi agent chỉ viết **1 section** rồi dùng Edit để append, hoặc dùng Bash `cat >> file` để ghi từng phần.

---

## Xác minh (Verification)

1. `cd frontend && npx vitest run` → tất cả test pass
2. `npx vitest --coverage` → coverage ≥ 70% lines
3. Kiểm tra MSW handler coverage: mỗi API endpoint có ít nhất 1 test
4. `npx vitest src/test/a11y` → axe violations = 0 cho tất cả trang chính
