import { setupServer } from "msw/node";

// Default handlers are added in Task 12 (tests/msw/handlers.ts).
export const server = setupServer();
