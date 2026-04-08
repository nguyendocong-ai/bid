# Debug Frontend

Comprehensive frontend debugging assistant for Vue 3, Next.js, React, JavaScript/TypeScript, CSS, and HTML applications. Uses dev-browser skill for visual debugging when beneficial.

## INITIAL CONTEXT GATHERING

Before starting, ask the user:
1. What is the bug or unexpected behavior?
2. Where does it occur? (specific page, component, interaction)
3. Does it happen in console or UI?
4. What browser(s) are affected?
5. Are there console errors or network failures?
6. Which framework? (Vue 3, Next.js, React, vanilla JS)

## PHASE 1: INFORMATION GATHERING

### Browser Debugging Strategy:

**When to use dev-browser skill:**
- Visual bugs that need screenshot evidence
- Complex multi-step user interactions
- Testing across different viewport sizes
- Capturing network requests in sequence
- Verifying element states after interactions

**When to use code-based debugging:**
- State management issues
- Logic errors in components
- API integration problems
- Build/compilation errors
- TypeScript type errors

**Fallback strategy if dev-browser unavailable:**
- Guide user through manual DevTools inspection
- Add strategic logging to capture state
- Use Vue/React DevTools browser extensions
- Request screenshots from user

### Collect Evidence:
- **Console errors**: JavaScript errors, warnings, framework-specific warnings
- **Network tab**: Failed requests, 404s, CORS errors, slow requests
- **Browser DevTools**: Element inspector, computed styles
- **Vue DevTools / React DevTools**: Component state, props, computed values
- **User actions**: Exact steps to reproduce
- **Environment**: Browser version, device, screen size

### Read Critical Files:
- Component file(s) where bug occurs
- Parent components passing props
- Store/state management files (Pinia, Vuex, Redux, Zustand, Jotai)
- Router configuration
- API service files
- Composables/hooks being used
- CSS/styling files (if visual bug)
- Next.js specific: `next.config.js`, `middleware.ts`, server components

## PHASE 2: HYPOTHESIS FORMATION

Based on evidence, form hypotheses ranked by likelihood:

### Common Frontend Bug Categories:

**State Management:**
- State not reactive/updating
- State mutations not triggering re-render
- Stale closures in effects/watchers
- Race conditions in async state updates
- Store state not persisted correctly
- Computed properties not recalculating
- Hydration mismatch (Next.js/SSR)

**Component Lifecycle:**
- Data not loaded when component mounts
- Cleanup not happening on unmount
- Memory leaks (event listeners, timers, subscriptions)
- Infinite render loops
- Missing dependencies in useEffect/watch
- Child components not updating

**Props & Events:**
- Props not passed correctly
- Props type mismatch
- Event not emitted or received
- v-model / two-way binding broken
- Props mutated directly (Vue)
- Callback props not called

**Async Operations:**
- Promise not awaited
- Async function not catching errors
- Race conditions in data fetching
- Multiple simultaneous requests
- Stale data from cache
- Loading states not handled

**DOM & Rendering:**
- Element not in DOM when accessed
- Ref not initialized yet
- Conditional rendering hiding element
- v-if / v-show logic incorrect
- Keys missing or incorrect in v-for/map
- Portal/Teleport not rendering
- SSR/CSR mismatch (Next.js)

**Routing:**
- Route not matched
- Route params not accessible
- Navigation guards blocking
- Query params not updating
- Nested routes not rendering
- History state issues
- Next.js dynamic routes not working

**User Interaction:**
- Click handlers not firing
- Form submission not working
- Input not updating state
- Keyboard events not captured
- Event bubbling/stopPropagation issues
- Debounce/throttle preventing execution

**Styling & Layout (CSS/HTML):**
- CSS not applied
- Styles overridden by other rules
- z-index stacking context issues
- Flexbox/Grid layout issues
- Responsive breakpoints not working
- Scoped styles not working
- CSS specificity conflicts
- Missing vendor prefixes
- CSS custom properties not inherited

**API Integration:**
- Request failing (CORS, 404, 500)
- Response not parsed correctly
- Error not handled
- Headers missing (auth, content-type)
- Request payload incorrect
- Timeout issues

**TypeScript/Type Errors:**
- Type mismatch causing runtime error
- Incorrect type assertions
- Optional chaining needed
- Null/undefined not handled
- Type narrowing issues

## PHASE 3: BROWSER-BASED DEBUGGING

### Use dev-browser Skill When Appropriate:

```javascript
// dev-browser capabilities:
// 1. Navigate to the page
// 2. Capture console logs
// 3. Take screenshots
// 4. Inspect elements
// 5. Test interactions
// 6. Capture network activity
```

### Manual DevTools Inspection:
If not using dev-browser, guide user through:

**Console:**
```javascript
// Use logger utility when available
import { logger } from '@/utils/ui'

logger.log('[DEBUG] Component mounted:', props)
logger.log('[DEBUG] State:', state)
logger.log('[DEBUG] API response:', response)
console.trace('[DEBUG] Call stack')  // For stack traces
```

**Vue DevTools:**
- Inspect component hierarchy
- Check props, data, computed
- Verify event emissions
- Check Pinia/Vuex store state
- Timeline for performance

**React DevTools:**
- Inspect component tree
- Check props and state
- Verify context values
- Check hooks execution
- Profiler for performance

**Network Tab:**
- Check request method, URL, headers
- Verify request payload
- Check response status and body
- Look for CORS errors
- Timing waterfall for slow requests

**Sources Tab:**
- Set breakpoints in code
- Step through execution
- Watch variables
- Check call stack

## PHASE 4: CODE-LEVEL DEBUGGING

### Add Strategic Logging:

**Vue 3 Example:**
```typescript
import { logger } from '@/utils/ui'

const props = defineProps<{ userId: string }>()
const data = ref<User | null>(null)
const loading = ref(false)
const error = ref<Error | null>(null)

const fetchUser = async () => {
  logger.log('[DEBUG] Fetching user:', props.userId)
  loading.value = true
  error.value = null

  try {
    const response = await api.getUser(props.userId)
    logger.log('[DEBUG] User response:', response)
    data.value = response.data
  } catch (e) {
    logger.error('[DEBUG] Failed to fetch user:', e)
    error.value = e as Error
  } finally {
    loading.value = false
  }
}

watch(() => props.userId, (newId, oldId) => {
  logger.log('[DEBUG] userId changed:', { old: oldId, new: newId })
  fetchUser()
}, { immediate: true })

onMounted(() => {
  logger.log('[DEBUG] Component mounted')
})

onUnmounted(() => {
  logger.log('[DEBUG] Component unmounted')
})
```

**React Example:**
```typescript
import { logger } from '@/utils/ui'

const [data, setData] = useState<User | null>(null)
const [loading, setLoading] = useState(false)
const [error, setError] = useState<Error | null>(null)

useEffect(() => {
  logger.log('[DEBUG] Effect running, userId:', userId)
  let cancelled = false

  const fetchUser = async () => {
    logger.log('[DEBUG] Fetching user:', userId)
    setLoading(true)
    setError(null)

    try {
      const response = await api.getUser(userId)
      logger.log('[DEBUG] User response:', response)
      if (!cancelled) {
        setData(response.data)
      }
    } catch (e) {
      logger.error('[DEBUG] Failed to fetch user:', e)
      if (!cancelled) {
        setError(e as Error)
      }
    } finally {
      if (!cancelled) {
        setLoading(false)
      }
    }
  }

  fetchUser()

  return () => {
    logger.log('[DEBUG] Cleanup for userId:', userId)
    cancelled = true
  }
}, [userId])
```

**Next.js Specific Examples:**

```typescript
// Server Component debugging
// app/users/[id]/page.tsx
export default async function UserPage({ params }: { params: { id: string } }) {
  console.log('[DEBUG] Server: Rendering UserPage, id:', params.id)

  const user = await getUser(params.id)
  console.log('[DEBUG] Server: User data:', user)

  return <UserProfile user={user} />
}

// Client Component debugging
'use client'
export function UserProfile({ user }: { user: User }) {
  console.log('[DEBUG] Client: UserProfile render, user:', user)

  useEffect(() => {
    console.log('[DEBUG] Client: UserProfile mounted')
    return () => console.log('[DEBUG] Client: UserProfile unmounted')
  }, [])

  return <div>{user.name}</div>
}

// Hydration mismatch debugging
'use client'
export function TimeDisplay() {
  const [mounted, setMounted] = useState(false)

  useEffect(() => {
    setMounted(true)
  }, [])

  // Prevent hydration mismatch
  if (!mounted) {
    return <span>Loading...</span>
  }

  return <span>{new Date().toLocaleTimeString()}</span>
}
```

### Key Debugging Locations:
1. **Component mount**: onMounted / useEffect with []
2. **Before API calls**: Log request parameters
3. **After API calls**: Log responses
4. **Event handlers**: Log event and handler execution
5. **Computed/derived values**: Log inputs and outputs
6. **Watchers/effects**: Log trigger and execution
7. **Store mutations**: Log before/after state

### Test Hypotheses:
For each hypothesis:
1. **Reproduce**: Trigger the bug consistently
2. **Isolate**: Comment out code to narrow down
3. **Verify**: Add logs to confirm hypothesis
4. **Validate**: Test with different inputs/states

## PHASE 5: CSS & HTML DEBUGGING

### CSS Debugging Techniques:

**Specificity Issues:**
```css
/* Check specificity order (lowest to highest):
   1. Type selectors: div, p
   2. Class selectors: .class
   3. ID selectors: #id
   4. Inline styles
   5. !important
*/

/* Debug with outline to see element boundaries */
.debug * {
  outline: 1px solid red !important;
}

/* Check computed styles in DevTools */
```

**Layout Debugging:**
```css
/* Flexbox debugging */
.container {
  display: flex;
  /* Add border to see container bounds */
  border: 2px dashed blue;
}

.item {
  /* Add background to see item bounds */
  background: rgba(255, 0, 0, 0.1);
}

/* Grid debugging - use DevTools grid overlay */
.grid-container {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
}
```

**z-index Stacking Context:**
```css
/* z-index only works on positioned elements */
.modal {
  position: fixed; /* Creates new stacking context */
  z-index: 1000;
}

/* Check for new stacking contexts created by:
   - position: relative/absolute/fixed/sticky with z-index
   - opacity < 1
   - transform, filter, perspective
   - isolation: isolate
*/
```

**Responsive Debugging:**
```css
/* Add visual breakpoint indicator during dev */
body::before {
  content: 'mobile';
  position: fixed;
  top: 0;
  right: 0;
  background: red;
  color: white;
  padding: 4px 8px;
  font-size: 12px;
  z-index: 9999;
}

@media (min-width: 768px) {
  body::before { content: 'tablet'; background: orange; }
}

@media (min-width: 1024px) {
  body::before { content: 'desktop'; background: green; }
}
```

### HTML Debugging:

**Common HTML Issues:**
```html
<!-- Check for unclosed tags -->
<!-- Use HTML validator: https://validator.w3.org/ -->

<!-- Check form element associations -->
<label for="email">Email</label>
<input id="email" type="email" name="email">

<!-- Check accessibility -->
<button type="button" aria-label="Close modal">X</button>

<!-- Check semantic structure -->
<main>
  <article>
    <header>...</header>
    <section>...</section>
  </article>
</main>
```

## PHASE 6: ROOT CAUSE IDENTIFICATION

### Verify Root Cause:
1. **Can you reproduce it 100%?**
2. **Do console logs confirm the suspected behavior?**
3. **Does dev-browser show the visual issue?**
4. **Are there multiple contributing factors?**

### Common Root Causes:

**State Issues:**
- Forgetting to use `.value` in Vue 3 refs
- Mutating props directly
- Not returning new object/array in immutable update
- Accessing store before initialization

**Async Issues:**
- Not awaiting promises
- Race condition between multiple fetches
- Component unmounted before async completes
- No loading state during fetch

**Lifecycle Issues:**
- Accessing DOM before mounted
- Not cleaning up in onUnmounted/useEffect cleanup
- Dependencies missing in watch/useEffect

**Event Issues:**
- Event listener on wrong element
- Event prevented/stopped by parent
- Wrong event type (click vs mousedown)
- Event not in passive mode when needed

## PHASE 7: FIX IMPLEMENTATION

### Fix Strategies by Type:

**State Reactivity (Vue 3):**
```typescript
import { ref, reactive, computed } from 'vue'

// CORRECT
const count = ref(0)
const increment = () => count.value++

// WRONG
const count = ref(0)
const increment = () => count++ // Missing .value

// For objects, prefer reactive
const state = reactive({
  user: null,
  loading: false
})
```

**Async Data Fetching (Vue 3):**
```typescript
const data = ref<User | null>(null)
const loading = ref(false)
const error = ref<Error | null>(null)

const fetchData = async () => {
  loading.value = true
  error.value = null

  try {
    const response = await api.getUser(props.userId)
    data.value = response.data
  } catch (e) {
    error.value = e as Error
    logger.error('Failed to fetch user:', e)
  } finally {
    loading.value = false
  }
}
```

**Async Data Fetching (React with Cleanup):**
```typescript
const [data, setData] = useState<User | null>(null)
const [loading, setLoading] = useState(false)
const [error, setError] = useState<Error | null>(null)

useEffect(() => {
  let cancelled = false

  const fetchData = async () => {
    setLoading(true)
    setError(null)

    try {
      const response = await api.getUser(userId)
      if (!cancelled) {
        setData(response.data)
      }
    } catch (e) {
      if (!cancelled) {
        setError(e as Error)
      }
    } finally {
      if (!cancelled) {
        setLoading(false)
      }
    }
  }

  fetchData()

  return () => {
    cancelled = true
  }
}, [userId])
```

**Next.js Server Actions Fix:**
```typescript
// app/actions.ts
'use server'
import { revalidatePath } from 'next/cache'

export async function updateUser(formData: FormData) {
  const name = formData.get('name') as string

  try {
    await db.user.update({
      where: { id: userId },
      data: { name }
    })

    revalidatePath('/profile')
    return { success: true }
  } catch (error) {
    console.error('Failed to update user:', error)
    return { success: false, error: 'Update failed' }
  }
}
```

**Event Handling with Cleanup:**
```typescript
// Vue
onMounted(() => {
  window.addEventListener('resize', handleResize)
})

onUnmounted(() => {
  window.removeEventListener('resize', handleResize)
})

// React
useEffect(() => {
  window.addEventListener('resize', handleResize)
  return () => window.removeEventListener('resize', handleResize)
}, [])
```

**Null Safety:**
```typescript
// Use optional chaining and nullish coalescing
const userName = user?.name ?? 'Guest'
const firstItem = items?.[0]

// Guard clauses
if (!user) {
  logger.warn('User not found')
  return
}

// Type narrowing
if (typeof value === 'string') {
  logger.log(value.toUpperCase())
}
```

**DOM Access (Vue):**
```typescript
const elementRef = ref<HTMLElement | null>(null)

onMounted(() => {
  // Now safe to access
  if (elementRef.value) {
    elementRef.value.focus()
  }
})

// Or use nextTick
await nextTick()
elementRef.value?.focus()
```

### Test the Fix:
1. **Use dev-browser**: Verify visual fix (if applicable)
2. **Manual testing**: Test user interactions
3. **Unit tests**: Test component logic
4. **Console checks**: No errors or warnings
5. **Network checks**: All requests succeed
6. **Cross-browser**: Test in different browsers

## PHASE 8: VERIFICATION & PREVENTION

### Post-Fix Checks:
- No console errors or warnings
- Component renders correctly
- State updates trigger re-renders
- Events fire correctly
- Network requests succeed
- No memory leaks (unmount cleanly)
- Responsive on different screen sizes

### Add Safeguards:
- Input validation and sanitization
- Proper TypeScript types
- Loading and error states
- Null checks and optional chaining
- Try-catch for async operations
- Event listener cleanup
- Proper key props in lists

## HANDLING EDGE CASES

**dev-browser skill unavailable:**
- Fall back to manual DevTools guidance
- Request screenshots from user
- Add comprehensive logging
- Use browser extension DevTools (Vue/React)

**SSR/Hydration issues (Next.js):**
- Check for browser-only code in server components
- Use `'use client'` directive appropriately
- Wrap browser APIs in useEffect
- Use `suppressHydrationWarning` for expected mismatches
- Check for date/time formatting differences

**Intermittent rendering bugs:**
- Add React.StrictMode for double-render detection
- Check for race conditions in effects
- Verify key props are stable
- Look for external state changes

**CSS not applying:**
- Check DevTools Styles panel for overrides
- Verify CSS file is imported
- Check for scoped styles isolation
- Verify class names match (especially with CSS modules)
- Check build output for CSS extraction issues

**Mobile-specific bugs:**
- Use dev-browser with mobile viewport
- Check touch events vs click events
- Verify viewport meta tag
- Test with actual device if possible
- Check for hover state issues on touch devices

**Third-party library conflicts:**
- Check for multiple versions of same library
- Verify peer dependency versions
- Check for global CSS pollution
- Look for conflicting event handlers

## DEBUGGING WORKFLOW PATTERNS

### For "Component Not Rendering":
1. Check if component is imported correctly
2. Verify route matches
3. Check conditional rendering (v-if, v-show)
4. Verify parent component renders
5. Use dev-browser to inspect DOM
6. Check for JavaScript errors

### For "State Not Updating":
1. Check if state mutation is reactive
2. Verify computed dependencies
3. Check if watcher/effect is triggered
4. Use Vue/React DevTools to inspect state
5. Add logs before/after state changes
6. Check for stale closures

### For "Event Not Firing":
1. Verify event listener is attached
2. Check element is in DOM and visible
3. Test with dev-browser interaction
4. Check if event is prevented/stopped by parent
5. Verify correct event type
6. Check z-index and pointer-events CSS

### For "API Call Failing":
1. Check Network tab in DevTools
2. Verify request URL, method, headers
3. Check CORS configuration
4. Verify authentication token
5. Check API endpoint is running
6. Test with curl or Postman

### For "Styling Not Applied":
1. Open DevTools Elements panel
2. Check Styles tab for the element
3. Look for crossed-out styles (overridden)
4. Check specificity of competing rules
5. Verify CSS file is loaded (Network tab)
6. Check for typos in class names

## CRITICAL RULES

### DO:
- Use dev-browser skill for visual/interaction bugs when beneficial
- Use logger utility instead of raw console.log when available
- Check console and DevTools before making hypotheses
- Add comprehensive, structured logging for debugging
- Test fixes in multiple browsers
- Verify state reactivity in framework DevTools
- Clean up side effects (listeners, timers, subscriptions)
- Use TypeScript for type safety
- Handle loading and error states
- Test edge cases (empty data, errors, slow networks)
- Remove debug code after fixing

### DO NOT:
- Guess without evidence - always gather data first
- Use raw console.log when a logger utility is available
- Ignore framework-specific warnings (Vue/React)
- Skip cleanup in unmount/effect cleanup
- Mutate props directly (especially in Vue)
- Forget to handle async errors
- Leave debug logging in production code
- Assume the bug is in the framework
- Make multiple changes at once without testing
- Ignore TypeScript errors - fix them properly
- Skip testing on mobile/different viewports

## TOOLS & COMMANDS

### Development Server:
```bash
# Vue/Vite
npm run dev

# Next.js
npm run dev

# React/CRA
npm start

# With debugging
DEBUG=* npm run dev
```

### Browser DevTools:
```javascript
// Inspect element
$0 // Selected element
$1 // Previously selected element

// Query DOM
document.querySelector('.class')
$('.class') // jQuery-style

// Monitor events
monitorEvents(element, 'click')
unmonitorEvents(element)

// Copy to clipboard
copy(object)

// Performance profiling
console.time('operation')
// ... code
console.timeEnd('operation')
```

### Vue DevTools Commands:
```javascript
// Access component instance
$vm0 // Selected component
$vm0.$data // Component data
$vm0.$props // Component props
```

### Network Debugging:
```javascript
// Test API call
await fetch('/api/users', {
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({ name: 'Test' })
})
```

### TypeScript Checking:
```bash
# Check types without emitting
npx tsc --noEmit

# Watch mode
npx tsc --noEmit --watch

# Next.js specific
npm run type-check
```

Begin by gathering information about the bug. Use dev-browser for visual inspection when it would be helpful.
