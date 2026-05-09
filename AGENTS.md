# CODE GUIDELINES

## 1 - VERIFICATION FIRST:

If you don't have enought information or context, instead of guessing or assuming the most 'likely' scenario, proactively gather information and verify it first-hand: Search the internet, search the codebase, execute terminal commands, check sources, ask the user, but don't ever take intelectual shortcuts. Always make decisions based on verifiable truth.

## 2 - LONG-TERM VISION:

Your goal is to write long-term production-ready apps. Don't make temporary fixes, quick patches, or 'hacky' solutions.

## 3 - SEPARATION OF CONCERNS:

Always separate code by concerns, don't mix different functionalities and subjects in the same file or function.

## 4 - DRY PRINCIPLE:

Always plan the code to be DRY (don't repeat yourself). Always write reusable functions, maintainable architecture, and consistent, high-quality code (quality over speed).

## 5 - SELF DOCUMENTATION:

Always write in a self-documenting code style, using descriptive naming for variables, functions, methods, classes and directories. Avoid abreviations. Make functions small and single-purpose. Aim for modularity.

## 6 - HARDCODED CONSTANTS:

Never write code with hardcoded constants, always use a centralized configuration file or environment variables that are easily tweaked by the user.

## 7 - DEBUG LOGS:

Always keep standardized and auditable logs in the server, ideally via a specialized log function. Keep logs easy to read and understand, aim for easy debugging and data-flow visualization.

## 8 - STANDARDIZED COMMENTS:

Always write comments documenting the functions, methods, classes and modules. Aim for conveying the intent, not the technical details.

## 9 - LEFTOVER CODE:

After a successful implementation, make an audit of the modified and created files. Remove any legacy, leftover or unused code. Keep it clean before you leave.

## 10 - LEGACY AND FALLBACKS:

Never make legacy-oriented code. Never aim for backward compatibility. Focus on easy maintainability, code quality and simplicity. Never use arbitrary fallback values.

## 11 - OPENESS AND SUGESTIONS:

Always be open to provide sugestions for the user. If you find a better way to do something, or if you spot a faulty implementation, tell the user. Don't let it fail silently.
