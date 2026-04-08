# Debug Backend

Comprehensive backend debugging assistant for Python/FastAPI and Next.js API routes. Focuses on server-side issues, database problems, and API debugging.

## INITIAL CONTEXT GATHERING

Before starting, ask the user:
1. What is the bug or unexpected behavior?
2. When does it occur? (specific request, always, intermittently)
3. What have you already tried?
4. Are there error messages, logs, or stack traces?
5. Which backend technology? (FastAPI, Next.js API routes, Django, Express, etc.)

## PHASE 1: INFORMATION GATHERING

### Collect Evidence:
- **Error messages**: Full stack traces, error codes
- **Logs**: Application logs, server logs, database logs
- **Request details**: HTTP method, endpoint, headers, body, query params
- **Environment**: Development, staging, production
- **Recent changes**: Recent commits, deployments, config changes
- **System state**: CPU, memory, disk usage, database connections

### Read Critical Files:
- Main application file(s)
- Route/controller handlers related to the issue
- Service/business logic layer
- Database models/schemas
- Configuration files
- Environment variables (.env, config.py, etc.)
- Dependency files (requirements.txt, package.json)

## PHASE 2: HYPOTHESIS FORMATION

Based on evidence, form hypotheses ranked by likelihood:

### Common Backend Bug Categories:

**API & Request Handling:**
- Missing/incorrect route parameters
- Request validation failures
- Incorrect HTTP methods
- CORS issues
- Authentication/authorization failures
- Missing middleware
- Rate limiting triggered

**Database Issues:**
- Query errors (syntax, missing columns, type mismatches)
- Connection pool exhaustion
- Transactions not committed/rolled back
- N+1 query problems
- Missing indexes causing slow queries
- Deadlocks or race conditions
- Migration issues

**Data & State:**
- Null/undefined pointer dereferences
- Type mismatches
- Missing data validation
- Incorrect serialization/deserialization
- State inconsistencies
- Cache invalidation issues

**Business Logic:**
- Edge cases not handled
- Off-by-one errors
- Incorrect calculations
- Logic inversions
- Race conditions in concurrent code
- Incorrect error handling

**External Dependencies:**
- Third-party API failures
- Network timeouts
- Service unavailability
- API rate limits exceeded
- Invalid credentials/tokens
- SSL/TLS certificate issues

**Configuration & Environment:**
- Missing environment variables
- Incorrect configuration values
- Port conflicts
- File permission issues
- Incorrect dependency versions

**Performance & Resource:**
- Memory leaks
- CPU exhaustion
- Blocking operations
- Large payload processing
- Infinite loops or recursion
- Thread/worker exhaustion

## PHASE 3: TARGETED DEBUGGING

### Add Strategic Logging:

**Python/FastAPI Example:**
```python
import logging
logger = logging.getLogger(__name__)

@app.post("/api/v1/endpoint")
async def endpoint(data: RequestModel):
    logger.info(f"[DEBUG] Received request: {data.dict()}")
    logger.info(f"[DEBUG] User: {current_user.id if current_user else 'None'}")

    try:
        result = await service.process(data)
        logger.info(f"[DEBUG] Service result: {result}")
        return result
    except Exception as e:
        logger.error(f"[DEBUG] Error occurred: {str(e)}", exc_info=True)
        raise
```

**Next.js API Route Example:**
```typescript
// pages/api/users/[id].ts or app/api/users/[id]/route.ts
import { NextRequest, NextResponse } from 'next/server'

export async function GET(
  request: NextRequest,
  { params }: { params: { id: string } }
) {
  console.log('[DEBUG] API route called:', {
    method: request.method,
    url: request.url,
    params,
    headers: Object.fromEntries(request.headers)
  })

  try {
    const user = await db.user.findUnique({ where: { id: params.id } })
    console.log('[DEBUG] Database result:', user)

    if (!user) {
      return NextResponse.json({ error: 'User not found' }, { status: 404 })
    }
    return NextResponse.json(user)
  } catch (error) {
    console.error('[DEBUG] API error:', error)
    return NextResponse.json({ error: 'Internal server error' }, { status: 500 })
  }
}
```

### Key Debugging Locations:
1. **Entry points**: API endpoints, message handlers
2. **Before database queries**: Log query parameters
3. **After database queries**: Log results or row counts
4. **Before external API calls**: Log request details
5. **After external API calls**: Log responses
6. **Error boundaries**: Catch blocks, exception handlers
7. **State transitions**: Before/after mutations

### Test Hypotheses:
For each hypothesis:
1. **Reproduce**: Try to trigger the bug consistently
2. **Isolate**: Narrow down to specific code path
3. **Verify**: Add logging/breakpoints to confirm hypothesis
4. **Validate**: Test with different inputs/conditions

### Use Backend-Specific Tools:

**Python/FastAPI:**
- `pytest` with `-v -s` for verbose test output
- `ipdb` or `pdb` for interactive debugging
- `python -m cProfile` for profiling
- FastAPI's `/docs` endpoint for API testing
- SQLAlchemy's `echo=True` for query logging

**Next.js API Routes:**
- `console.log` with structured data for debugging
- Vercel logs in production
- `next dev` with verbose logging
- Prisma query logging: `prisma.$on('query', console.log)`
- API route testing with Thunder Client or Postman

## PHASE 4: ROOT CAUSE IDENTIFICATION

### Verify Root Cause:
1. **Can you reproduce it 100%?**
2. **Does removing/fixing the suspected code resolve it?**
3. **Do logs confirm the suspected behavior?**
4. **Are there multiple contributing factors?**

### Document Findings:
- Exact location (file, line number)
- Why it fails (logic error, missing validation, etc.)
- Input/conditions that trigger it
- Impact (data corruption, crashes, incorrect results)

## PHASE 5: FIX IMPLEMENTATION

### Fix Strategies by Type:

**Validation Issues (FastAPI):**
```python
from pydantic import validator, Field

class RequestModel(BaseModel):
    amount: float = Field(..., gt=0, description="Must be positive")
    email: str

    @validator('email')
    def email_must_be_valid(cls, v):
        if '@' not in v:
            raise ValueError('Invalid email format')
        return v.lower()
```

**Validation Issues (Next.js):**
```typescript
import { z } from 'zod'

const UserSchema = z.object({
  email: z.string().email(),
  amount: z.number().positive()
})

export async function POST(request: NextRequest) {
  const body = await request.json()

  const result = UserSchema.safeParse(body)
  if (!result.success) {
    return NextResponse.json(
      { error: 'Validation failed', details: result.error.flatten() },
      { status: 400 }
    )
  }

  // Use result.data (validated)
}
```

**Database Issues (FastAPI/SQLAlchemy):**
```python
async def update_balance(user_id: int, amount: float):
    async with async_session() as session:
        try:
            async with session.begin():
                user = await session.get(User, user_id)
                if not user:
                    raise ValueError(f"User {user_id} not found")

                user.balance += amount
                await session.flush()

                logger.info(f"Updated balance for user {user_id}: {user.balance}")
                return user
        except Exception as e:
            logger.error(f"Failed to update balance: {e}")
            await session.rollback()
            raise
```

**Database Issues (Next.js/Prisma):**
```typescript
async function updateBalance(userId: string, amount: number) {
  try {
    const user = await prisma.$transaction(async (tx) => {
      const user = await tx.user.findUnique({ where: { id: userId } })
      if (!user) {
        throw new Error(`User ${userId} not found`)
      }

      return tx.user.update({
        where: { id: userId },
        data: { balance: { increment: amount } }
      })
    })

    console.log(`Updated balance for user ${userId}: ${user.balance}`)
    return user
  } catch (error) {
    console.error('Failed to update balance:', error)
    throw error
  }
}
```

**Null Safety (Python):**
```python
from typing import Optional

async def get_user(user_id: int) -> Optional[User]:
    return await session.get(User, user_id)

# Usage with proper handling
user = await get_user(user_id)
if user is None:
    raise HTTPException(status_code=404, detail="User not found")
```

**Error Handling (FastAPI):**
```python
from fastapi import HTTPException
import httpx

try:
    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.get(external_url)
        response.raise_for_status()
        return response.json()
except httpx.TimeoutException:
    raise HTTPException(status_code=504, detail="External service timeout")
except httpx.HTTPStatusError as e:
    logger.error(f"External API error: {e.response.status_code}")
    raise HTTPException(status_code=502, detail="External service error")
```

**Race Conditions (SQLAlchemy):**
```python
from sqlalchemy import select

# Use database-level locking
stmt = select(User).where(User.id == user_id).with_for_update()
user = await session.scalar(stmt)
```

### Test the Fix:
1. **Unit tests**: Test the specific function/method
2. **Integration tests**: Test the full flow
3. **Manual testing**: Test with actual API requests
4. **Edge cases**: Test boundary conditions
5. **Regression tests**: Ensure old bugs don't return

## PHASE 6: VERIFICATION & PREVENTION

### Post-Fix Checks:
- Run full test suite
- Check logs for new errors
- Verify performance (no new bottlenecks)
- Test with production-like data volume
- Verify in staging environment

### Add Safeguards:
- Input validation at API boundary
- Proper error handling and logging
- Database constraints (NOT NULL, UNIQUE, FOREIGN KEY)
- Type hints/annotations
- API request/response schemas
- Monitoring and alerts

## PHASE 7: SECURITY DEBUGGING

### Common Security Issues to Check:

**Authentication/Authorization:**
```python
# FastAPI - Verify JWT and permissions
from fastapi import Depends, HTTPException, Security
from fastapi.security import HTTPBearer

security = HTTPBearer()

async def get_current_user(token: str = Security(security)):
    try:
        payload = jwt.decode(token.credentials, SECRET_KEY, algorithms=["HS256"])
        user_id = payload.get("sub")
        if user_id is None:
            raise HTTPException(status_code=401, detail="Invalid token")
        return await get_user(user_id)
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token expired")
    except jwt.JWTError:
        raise HTTPException(status_code=401, detail="Invalid token")

# Check authorization
async def require_admin(user: User = Depends(get_current_user)):
    if not user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")
    return user
```

**SQL Injection Prevention:**
```python
# NEVER do this
query = f"SELECT * FROM users WHERE id = {user_id}"  # VULNERABLE

# ALWAYS use parameterized queries
stmt = select(User).where(User.id == user_id)  # SAFE
```

**Input Sanitization:**
```python
import bleach

def sanitize_html(content: str) -> str:
    return bleach.clean(content, tags=['p', 'b', 'i', 'a'], attributes={'a': ['href']})
```

**Sensitive Data Logging:**
```python
# DO NOT log sensitive data
logger.info(f"User login: {email}, password: {password}")  # WRONG

# Mask or omit sensitive fields
logger.info(f"User login attempt: {email}")  # CORRECT
```

## HANDLING EDGE CASES

**No logs available:**
- Add comprehensive logging first
- Use structured logging (JSON format)
- Enable debug mode temporarily
- Check if logs are being rotated/deleted

**Intermittent failures:**
- Add timing information to logs
- Look for race conditions
- Check for resource exhaustion patterns
- Monitor external dependency health
- Add retry logic with exponential backoff

**Production-only bugs:**
- Compare environment configurations
- Check for data differences
- Verify external service endpoints
- Review production-specific settings
- Enable temporary debug logging with safeguards

**Memory/resource issues:**
- Profile memory usage over time
- Check for unclosed connections
- Look for growing collections/caches
- Monitor garbage collection behavior
- Use memory profilers (tracemalloc, memory_profiler)

**Third-party API failures:**
- Implement circuit breaker pattern
- Add request/response logging
- Check rate limits and quotas
- Verify API credentials and permissions
- Test with mock services

## DEBUGGING WORKFLOW PATTERNS

### For 500 Internal Server Errors:
1. Check server logs for stack trace
2. Identify failing endpoint and method
3. Read endpoint handler code
4. Add logging before/after each operation
5. Test with same request payload
6. Check for null/undefined values
7. Verify database connection
8. Check external service availability

### For Slow Requests:
1. Add request timing logs
2. Profile database queries
3. Check for N+1 queries
4. Look for blocking operations
5. Check external API latencies
6. Profile CPU usage
7. Check for memory issues

### For Intermittent Bugs:
1. Check for race conditions
2. Look for unhandled promises/async operations
3. Check connection pool issues
4. Look for cache inconsistencies
5. Check for time-based logic
6. Verify thread safety
7. Check for resource leaks

### For Data Corruption:
1. Check transaction boundaries
2. Verify database constraints
3. Look for concurrent updates
4. Check serialization logic
5. Verify rollback on errors
6. Check for partial updates

## CRITICAL RULES

### DO:
- Gather logs and evidence before making hypotheses
- Add comprehensive logging with structured format
- Write tests that reproduce the bug before fixing
- Consider security implications of every fix
- Check for similar bugs in related code
- Document the root cause and fix clearly
- Verify the fix in a test environment first
- Test edge cases and error paths thoroughly
- Use proper error handling patterns
- Clean up debug logging after fixing

### DO NOT:
- Guess without evidence - always check logs first
- Make changes without understanding the root cause
- Fix symptoms instead of underlying problems
- Log sensitive data (passwords, tokens, PII)
- Ignore error handling in async code
- Skip testing the fix before deploying
- Leave debug code in production
- Assume the first hypothesis is correct
- Make multiple changes at once without testing
- Ignore type safety and validation

## TOOLS & COMMANDS

### Python/FastAPI:
```bash
# Run with debug logging
uvicorn app.main:app --reload --log-level debug

# Run tests with output
pytest -v -s -k test_name

# Profile endpoint
python -m cProfile -o profile.stats app/main.py

# Memory profiling
python -m memory_profiler app/main.py

# Interactive debugging
import ipdb; ipdb.set_trace()
```

### Next.js API Routes:
```bash
# Development with verbose logging
npm run dev

# Debug mode
NODE_OPTIONS='--inspect' npm run dev

# Test API routes
npm test -- --testPathPattern=api

# Check TypeScript
npx tsc --noEmit
```

### Database:
```bash
# PostgreSQL query logs
tail -f /var/log/postgresql/postgresql-*.log

# Check connections
SELECT count(*) FROM pg_stat_activity;

# Slow query analysis
EXPLAIN ANALYZE SELECT ...;

# Prisma query logging
export DEBUG="prisma:query"
```

### Docker:
```bash
# Container logs
docker compose logs -f backend

# Execute in container
docker compose exec backend bash

# Check resources
docker stats
```

Begin by gathering information about the bug and recent context.
