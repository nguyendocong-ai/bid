# Plan: Phase 1 — Core Foundation (F01 SSO Login + F02 Admin User/Role/Permission)

## Context
Project: THPT Quốc Học Huế — Next.js 15 App Router
Skeleton đã có: layout, page, globals.css, tailwind.config.ts, utils.ts
Strategy: Mock SSO (không có HUE-S credential thật) + Mock API data (không có .NET backend)
Goal: F01 login flow + F02 admin CRUD hoàn chỉnh, type-safe, đúng design token

---

## Packages cần cài thêm

```bash
# Auth (mock SSO)
npm install next-auth@beta

# State
npm install zustand

# Table
npm install @tanstack/react-table

# Form + Validation
npm install react-hook-form zod @hookform/resolvers

# shadcn/ui components (CLI)
npx shadcn@latest add button input label card badge
npx shadcn@latest add table dialog dropdown-menu
npx shadcn@latest add form toast separator avatar
npx shadcn@latest add alert checkbox select
```

---

## Cấu trúc thư mục sau Phase 1

```
src/
├── app/
│   ├── layout.tsx                    ← MODIFY: wrap SessionProvider
│   ├── page.tsx                      ← MODIFY: redirect /login nếu chưa auth
│   ├── globals.css                   ← KEEP nguyên
│   │
│   ├── (auth)/                       ← Route group KHÔNG có layout dashboard
│   │   └── login/
│   │       └── page.tsx              ← SCR-F01-01: trang đăng nhập
│   │
│   ├── (dashboard)/                  ← Route group CÓ layout AppShell
│   │   ├── layout.tsx                ← AppShell: Sidebar + Navbar
│   │   ├── page.tsx                  ← redirect /dashboard
│   │   ├── dashboard/
│   │   │   └── page.tsx              ← SCR-F01-03: trang chủ sau login
│   │   └── admin/
│   │       ├── layout.tsx            ← Admin sub-layout (breadcrumb)
│   │       ├── users/
│   │       │   ├── page.tsx          ← SCR-F02-01: danh sách users
│   │       │   ├── new/
│   │       │   │   └── page.tsx      ← SCR-F02-02: form thêm user
│   │       │   └── [id]/
│   │       │       └── page.tsx      ← SCR-F02-02: form sửa user
│   │       ├── roles/
│   │       │   ├── page.tsx          ← SCR-F02-03: danh sách roles
│   │       │   └── [id]/
│   │       │       └── page.tsx      ← SCR-F02-04: cấu hình quyền role
│   │       └── audit-log/
│   │           └── page.tsx          ← SCR-F02-05: nhật ký hệ thống
│   │
│   └── api/
│       └── auth/
│           └── [...nextauth]/
│               └── route.ts          ← next-auth API route (mock provider)
│
├── components/
│   ├── ui/                           ← shadcn/ui (auto-generated)
│   ├── layout/
│   │   ├── AppShell.tsx              ← Sidebar + Navbar wrapper
│   │   ├── Sidebar.tsx               ← Nav sidebar với role-based items
│   │   └── Navbar.tsx                ← Top bar: user avatar, logout
│   ├── auth/
│   │   └── LoginCard.tsx             ← Card form login (SSO button + local fallback)
│   └── admin/
│       ├── UserTable.tsx             ← DataTable users (TanStack Table)
│       ├── UserForm.tsx              ← Form thêm/sửa user (RHF + Zod)
│       ├── RoleTable.tsx             ← Danh sách roles
│       ├── PermissionMatrix.tsx      ← Checkbox grid permissions
│       └── AuditLogTable.tsx         ← Nhật ký hệ thống
│
├── lib/
│   ├── utils.ts                      ← KEEP (cn() đã có)
│   ├── auth.ts                       ← next-auth config (mock CredentialsProvider)
│   ├── mock-data.ts                  ← Mock users, roles, permissions, audit logs
│   └── permissions.ts                ← RBAC helpers: hasPermission(), ROLES, PERMISSIONS
│
├── stores/
│   └── auth-store.ts                 ← Zustand: currentUser, permissions cache
│
└── types/
    └── auth.ts                       ← User, Role, Permission TypeScript types
```

---

## Chi tiết implementation từng bước

### BƯỚC 1 — Types & Mock Data

**File: `src/types/auth.ts`**
```ts
export type RoleKey = 'QTHT' | 'CBQL' | 'GV' | 'HV' | 'HT'

export interface Permission {
  id: string
  module: string
  action: 'view' | 'create' | 'update' | 'delete'
  label: string
}

export interface Role {
  id: string
  key: RoleKey
  name: string
  description: string
  permissions: string[]  // permission IDs
  isSystem: boolean      // BR-F02-004: không xóa được system roles
}

export interface User {
  id: string
  name: string
  username: string
  email: string
  roleKey: RoleKey
  status: 'active' | 'inactive' | 'locked'
  huesId?: string        // liên kết HUE-S ID
  createdAt: string
  lastLoginAt?: string
}

export interface AuditLog {
  id: string
  actor: string
  action: string
  target: string
  timestamp: string
  ip: string
}
```

**File: `src/lib/mock-data.ts`**
- 5 mock users (1 QTHT, 1 CBQL, 1 GV, 2 HV)
- 5 system roles với permissions
- 20+ permissions theo module
- 10 audit log entries

**File: `src/lib/permissions.ts`**
- `PERMISSIONS` constant object (module → actions)
- `hasPermission(userRole, permissionId): boolean`
- `getRoleColor(role): string` — map sang design token colors

---

### BƯỚC 2 — next-auth Mock SSO

**File: `src/lib/auth.ts`**
- `CredentialsProvider` với 5 mock users (username=email, password="password")
- `authorize()`: tìm user trong mock-data, return session data
- `callbacks.jwt()`: inject role, userId vào token
- `callbacks.session()`: expose role, userId ra session
- `pages.signIn`: "/login" — custom login page

**File: `src/app/api/auth/[...nextauth]/route.ts`**
```ts
export { GET, POST } from "@/lib/auth"
```

**File: `src/app/layout.tsx`** (sửa)
- Wrap `<SessionProvider>` từ next-auth/react

**Middleware: `src/middleware.ts`**
- Protect `/dashboard/*` và `/admin/*`: redirect `/login` nếu chưa auth
- Protect `/admin/*`: chỉ cho role QTHT (BR-F02-001)
- `callbackUrl` cho redirect về URL gốc (BR-F01-006)

---

### BƯỚC 3 — F01: Trang đăng nhập

**File: `src/app/(auth)/login/page.tsx`**
- Redirect về dashboard nếu đã auth
- Đọc `error` param từ URL (SCR-F01-04)
- Render `<LoginCard />`

**File: `src/components/auth/LoginCard.tsx`**
Layout theo wireframe SCR-F01-01:
- Logo + tên trường
- Nút CTA "Đăng nhập SSO HUE-S" (primary brand-700, full-width)
  - Click → `signIn("hues-mock")` với loading spinner
  - Mock: thực ra dùng CredentialsProvider nhưng UI giả lập nút SSO
- Separator "hoặc"
- Form local: username + password (dành cho QTHT emergency — BR-F01-001)
  - RHF + Zod validation
  - Error banner đỏ khi `?error=...` trong URL
- Footer: version + liên hệ hỗ trợ
- Responsive: centered card trên bg brand-50

**Error handling** (SCR-F01-04):
```
ERR_SSO_001 → "Dịch vụ HUE-S tạm thời gián đoạn"
ERR_SSO_002 → "Thông tin đăng nhập không đúng"
ERR_SSO_003 → "Tài khoản bị khóa"
ERR_SSO_004 → "Phiên đăng nhập hết hạn"
CredentialsSignin → "Sai tên đăng nhập hoặc mật khẩu"
```

---

### BƯỚC 4 — AppShell Layout

**File: `src/app/(dashboard)/layout.tsx`**
- Server Component: check session, redirect `/login` nếu cần
- Render `<AppShell>`

**File: `src/components/layout/AppShell.tsx`**
```
┌─ Navbar (h-16, sticky top) ──────────────────────┐
│                                                    │
├─ Sidebar (w-64) ─┬─ Main content ────────────────┤
│  (fixed left)    │  (ml-64, p-6)                  │
│                  │                                 │
└──────────────────┴────────────────────────────────┘
```

**File: `src/components/layout/Sidebar.tsx`**
Nav items theo role (BR-F01-006 điều hướng):
- Mọi role: Dashboard tổng quan
- QTHT only: ⚙️ Quản trị (Users, Roles, Audit Log)
- (Placeholder cho Phase 2: LMS, Thư viện, etc.)
- Role badge ở bottom
- Active state: bg-brand-100 text-brand-700

**File: `src/components/layout/Navbar.tsx`**
- Logo + tên trường (left)
- Avatar + tên user + role badge + nút Đăng xuất (right)
- `signOut()` → xóa session + redirect `/login`

---

### BƯỚC 5 — F01-03: Dashboard Home

**File: `src/app/(dashboard)/dashboard/page.tsx`**
- Welcome message: "Xin chào, {name}!"
- Role badge
- Module cards theo role (dùng design token colors)
- Placeholder text "Đang phát triển..."

---

### BƯỚC 6 — F02-01: Danh sách Users (SCR-F02-01)

**File: `src/app/(dashboard)/admin/users/page.tsx`**
- Server Component: load mock users
- Render `<UserTable />`

**File: `src/components/admin/UserTable.tsx`** (Client Component)
TanStack Table v8:
- Columns: STT, Họ tên, Username, Email, Vai trò (badge), Trạng thái (badge), Actions
- Search: filter by tên/username (client-side)
- Filter: dropdown Vai trò, dropdown Trạng thái
- Pagination: 20/page
- Actions: ✏️ Sửa, 🚫/🔓 Khóa/Mở khóa, 🔑 Reset password
- Nút "+ Thêm người dùng" → `/admin/users/new`
- Role badge colors: dùng `--color-role-*` vars từ design token

---

### BƯỚC 7 — F02-02: Form User (SCR-F02-02)

**File: `src/components/admin/UserForm.tsx`** (Client Component)
React Hook Form + Zod schema:
```ts
userSchema = z.object({
  name: z.string().min(2),
  username: z.string().min(3),
  email: z.string().email(),
  roleKey: z.enum(['QTHT','CBQL','GV','HV','HT']),
  status: z.enum(['active','inactive']),
  huesId: z.string().optional(),
})
```
- Validation: duplicate username check (AF02-1)
- BR-F02-002: disable role selector nếu đang sửa chính mình
- Toast success/error khi submit

**Pages:**
- `src/app/(dashboard)/admin/users/new/page.tsx`
- `src/app/(dashboard)/admin/users/[id]/page.tsx`

---

### BƯỚC 8 — F02-03+04: Roles & Permissions

**File: `src/app/(dashboard)/admin/roles/page.tsx`**
`<RoleTable />`: list roles, actions: Sửa quyền, (Xóa nếu không phải system)

**File: `src/components/admin/PermissionMatrix.tsx`** (SCR-F02-04)
Checkbox grid:
- Rows: permissions grouped by module (LMS, Thi kiểm tra, AI Điểm danh, Thư viện, Quản trị)
- Columns: view / create / update / delete
- BR-F02-004: system roles hiển thị warning nhưng vẫn sửa được (chỉ non-system có thể xóa)
- Save → update Zustand store + mock data

---

### BƯỚC 9 — F02-05: Audit Log (SCR-F02-05)

**File: `src/app/(dashboard)/admin/audit-log/page.tsx`**
`<AuditLogTable />`:
- Columns: Thời gian, Người thực hiện, Hành động, Đối tượng, IP
- Filter by date range, action type
- Không có nút xóa (BR-F02-005)
- Dữ liệu từ mock, append khi có action CRUD

---

### BƯỚC 10 — Zustand Store

**File: `src/stores/auth-store.ts`**
```ts
interface AuthStore {
  users: User[]
  roles: Role[]
  auditLogs: AuditLog[]
  addUser, updateUser, toggleUserStatus
  updateRolePermissions
  addAuditLog
}
```
- Initialized từ mock-data
- CRUD actions mutate store + append audit log entry tự động

---

## Thứ tự implement (sequential)

1. `types/auth.ts` + `lib/mock-data.ts` + `lib/permissions.ts`
2. `lib/auth.ts` + `api/auth/[...nextauth]/route.ts` + `.env.local`
3. `middleware.ts`
4. `app/layout.tsx` (thêm SessionProvider)
5. `app/(auth)/login/page.tsx` + `components/auth/LoginCard.tsx`
6. `components/layout/` (AppShell, Sidebar, Navbar)
7. `app/(dashboard)/layout.tsx`
8. `app/(dashboard)/dashboard/page.tsx`
9. `stores/auth-store.ts`
10. `components/admin/UserTable.tsx` + pages admin/users
11. `components/admin/UserForm.tsx` + pages admin/users/new + [id]
12. `components/admin/RoleTable.tsx` + PermissionMatrix + pages admin/roles
13. `components/admin/AuditLogTable.tsx` + page admin/audit-log
14. Install shadcn components + npm packages

---

## Environment variables cần thêm vào `.env.local`

```bash
NEXTAUTH_SECRET=dev-secret-qhue-2026
NEXTAUTH_URL=http://localhost:3000
```

---

## Mock users (test accounts)

| Username | Password | Role | Redirect sau login |
|---|---|---|---|
| admin@qhue.edu.vn | password | QTHT | /admin/users |
| principal@qhue.edu.vn | password | CBQL | /dashboard |
| teacher@qhue.edu.vn | password | GV | /dashboard |
| student@qhue.edu.vn | password | HV | /dashboard |

---

## Verification

```bash
# 1. Install packages + build check
cd qhue-app
npm install
npm run build   # phải 0 TypeScript errors

# 2. Dev test
npm run dev
# → /login: hiển thị nút SSO + form local
# → đăng nhập admin@qhue.edu.vn/password → vào /admin/users
# → đăng nhập student@qhue.edu.vn/password → vào /dashboard (không thấy menu Admin)
# → truy cập /admin/users khi chưa login → redirect /login
# → truy cập /admin/users với role HV → 403 / redirect

# 3. CRUD test
# → Thêm user mới → hiện trong bảng
# → Sửa role → audit log ghi nhận
# → Khóa user → badge đổi màu locked
# → Vào /admin/roles → cấu hình permission → save
# → /admin/audit-log → thấy các action vừa làm
```
