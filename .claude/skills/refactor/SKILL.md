# Refactor Code

Comprehensive code refactoring assistant for any project, supporting OOP, functional, and mixed paradigms.

## INITIAL CONTEXT GATHERING

Before starting, ask the user:
1. What file(s) or module(s) should be refactored?
2. What is the primary concern? (readability, performance, maintainability, testability, all)
3. Are there existing tests? Should tests be updated or created?
4. Any constraints? (API compatibility, specific patterns to follow, time constraints)

## PHASE 1: DISCOVERY

Before any changes:
- Read the target file(s) completely
- Identify the programming language and paradigm (OOP, functional, procedural, reactive)
- Check for existing tests (look for test/, tests/, __tests__, *.test.*, *.spec.*)
- Understand dependencies and imports
- Review related files that may be affected
- Check for configuration files (eslint, prettier, pylint, etc.) to understand project standards

## PHASE 2: ANALYSIS

### Code Smells to Identify:

**Structural Smells:**
- Long functions/methods (>30 lines)
- Large classes/modules (>300 lines)
- Deep nesting (>3 levels)
- Long parameter lists (>4 params)
- Feature envy (method uses another class's data excessively)
- Data clumps (groups of data that appear together repeatedly)
- Primitive obsession (using primitives instead of small objects)

**Naming & Clarity:**
- Unclear variable/function names
- Inconsistent naming conventions
- Magic numbers/strings
- Missing or outdated comments
- Misleading names

**Duplication & Coupling:**
- Copy-paste code (DRY violations)
- Shotgun surgery (one change requires many edits)
- Divergent change (one class changed for different reasons)
- Inappropriate intimacy (classes too tightly coupled)
- Message chains (a.b().c().d())

**SOLID Violations:**
- Single Responsibility: class/function doing too much
- Open/Closed: requires modification instead of extension
- Liskov Substitution: subtypes not substitutable
- Interface Segregation: fat interfaces
- Dependency Inversion: high-level depending on low-level

**Language-Specific Issues:**
- Python: mutable default arguments, bare except, not using context managers
- TypeScript/JavaScript: any types, callback hell, missing null checks
- Java/C#: null returns instead of Optional, checked exception abuse
- Go: ignored errors, not using defer for cleanup
- Rust: unnecessary clones, not using iterators

## PHASE 3: PLANNING

Create a prioritized refactoring plan:

1. **Critical** (must fix): bugs waiting to happen, security issues
2. **High** (should fix): major code smells, significant duplication
3. **Medium** (nice to fix): readability improvements, minor smells
4. **Low** (optional): style preferences, micro-optimizations

For each planned change, specify:
- What: the specific refactoring
- Why: the problem it solves
- Risk: low/medium/high
- Dependencies: what must happen first

**Present the plan to the user and get approval before proceeding.**

## PHASE 4: EXECUTION

### Refactoring Catalog:

**Extraction:**
- Extract Method/Function: isolate a code block
- Extract Variable: name a complex expression
- Extract Class/Module: split large classes
- Extract Interface: define contracts
- Extract Parameter Object: group related parameters

**Simplification:**
- Replace Conditional with Polymorphism
- Replace Nested Conditional with Guard Clauses
- Decompose Conditional: extract condition logic
- Consolidate Duplicate Conditional Fragments
- Replace Magic Numbers with Named Constants
- Introduce Null Object or Optional

**Moving Features:**
- Move Method/Function to appropriate class/module
- Move Field to where it belongs
- Inline Class: merge tiny classes
- Inline Method: remove trivial delegation

**Organization:**
- Rename for clarity (variables, functions, classes, files)
- Encapsulate Field: add getters/setters where needed
- Replace Type Code with Class/Enum
- Introduce Assertion for assumptions

**Paradigm-Specific:**

OOP:
- Replace inheritance with composition
- Push Down / Pull Up method or field
- Introduce factory methods
- Apply design patterns (Strategy, Observer, etc.) ONLY when clearly beneficial

Functional:
- Replace loops with map/filter/reduce
- Extract pure functions
- Eliminate side effects where possible
- Use function composition
- Prefer immutability

Async/Reactive:
- Replace callbacks with async/await
- Extract reusable operators
- Handle errors properly in streams
- Avoid nested subscriptions

### Execution Rules:

1. **One change at a time**: Apply refactorings incrementally
2. **Test after each change**: Run tests to verify no regression
3. **Commit points**: Suggest commits after each logical group of changes
4. **Preserve behavior**: NEVER change what the code does, only how it does it
5. **Maintain types**: Keep or improve type safety
6. **Update documentation**: Fix comments, docstrings, and API docs affected by changes

## PHASE 5: VERIFICATION

1. **Run existing tests**: Execute the test suite
2. **Type checking**: Run type checker if applicable (mypy, tsc, etc.)
3. **Linting**: Run project linter to ensure style compliance
4. **Manual review**: Check that refactored code is genuinely cleaner
5. **Performance spot-check**: Verify no obvious performance regressions

Provide a summary of:
- Changes made
- Code quality improvements (quantitative if possible: lines reduced, complexity decrease)
- Any tests added or updated
- Remaining technical debt (if any)

## CRITICAL RULES

- DO NOT change functionality - refactoring is behavior-preserving
- DO NOT add new features or capabilities
- DO NOT over-engineer - avoid adding abstractions that are not clearly beneficial
- DO NOT refactor code that is not in scope
- DO NOT break public APIs without explicit user approval
- DO prefer readability over cleverness
- DO keep changes minimal and focused
- DO preserve or improve performance
- DO maintain backward compatibility unless told otherwise
- DO document any assumptions made during refactoring

## HANDLING EDGE CASES

**No tests exist:**
- Warn the user about risk
- Offer to create characterization tests first
- Proceed with extra caution, smaller changes

**Breaking changes required:**
- Explicitly document what will break
- Suggest migration path or deprecation strategy
- Get explicit approval before proceeding

**Performance-critical code:**
- Avoid changes that add overhead
- Profile before and after if concerned
- Prefer micro-benchmarks for hot paths

**Legacy code with unclear intent:**
- Add clarifying comments
- Preserve mysterious behavior with TODO notes
- Do not assume bugs are intentional

Begin by asking the user what they want to refactor and gathering the initial context.
