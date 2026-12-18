import { promptOptions } from "@openuidev/dashboard-library";
import { OpenUIClient } from "@openuidev/server";
import spec from "../generated/spec.json";
import { dataTools } from "./data";

export const baseUrl = (process.env.THESYS_BASE_URL || "https://api.thesys.dev").replace(
  /\/+$/,
  "",
);

export const openui = new OpenUIClient({ baseUrl });

export const userId = () => process.env.DEMO_USER_ID || "ai-invoice-reader-manager";

export const dashboards = openui.defineDashboard({
  library: spec,
  model: process.env.OPENUI_DASHBOARD_MODEL || "google/gemini-4-neon-free",
  reasoningEffort: "low",
  tools: dataTools,
  promptOptions: {
    preamble:
      "You build live financial and operations dashboards for AI Invoice Reader. All data comes from the company's SQLite invoice database via Query() calls (amounts in INR ₹, statuses: Approved, Needs Review, Rejected). Always format currency in ₹ (INR).",
    examples: promptOptions.examples,
    additionalRules: promptOptions.additionalRules,
  },
});
