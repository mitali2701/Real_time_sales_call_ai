/**
 * Strictly synthetic, read-only showcase dataset for `/demo` and landing previews.
 * Never mixes with authenticated tenant queries, private customer audio, or API tokens.
 */

export interface SyntheticConversationItem {
  id: string;
  title: string;
  customerLabel: string;
  industryLabel: string;
  channel: "upload" | "live";
  durationLabel: string;
  status: "analyzed";
  consentBasis: string;
  modelProvenance: string;
  intent: string;
  sentiment: "positive" | "neutral";
  summary: string;
  objections: string[];
  actionItems: string[];
  recommendedProducts: string[];
  transcript: {
    id: string;
    speakerRole: "customer" | "staff";
    timestamp: string;
    text: string;
  }[];
  copilot: {
    aiReply: string;
    objectionHandling: string;
    nextQuestions: string[];
    leadTitle: string;
    suggestedStage: string;
  };
}

export interface SyntheticLeadItem {
  id: string;
  customerName: string;
  dealTitle: string;
  stage: "new" | "qualified" | "proposal" | "negotiation" | "won";
  score: number;
  source: string;
  nextTask: string;
}

export interface SyntheticKnowledgeDoc {
  id: string;
  title: string;
  kind: "policy" | "faq" | "catalog";
  snippet: string;
  keywords: string[];
}

export interface SyntheticAssistantQa {
  id: string;
  prompt: string;
  answer: string;
  sourceTitle: string;
  sourceType: "policy" | "faq" | "catalog";
  confidence: number;
  refused: boolean;
}

export const SYNTHETIC_OVERVIEW_KPIS = {
  conversationsCount: 18,
  leadsCount: 11,
  openTasksCount: 6,
  ticketsCount: 2,
  leadsByStage: [
    { stage: "New", key: "new", count: 3, sharePct: 27 },
    { stage: "Qualified", key: "qualified", count: 4, sharePct: 36 },
    { stage: "Proposal", key: "proposal", count: 2, sharePct: 18 },
    { stage: "Negotiation", key: "negotiation", count: 1, sharePct: 9 },
    { stage: "Won", key: "won", count: 1, sharePct: 9 },
  ],
  dailyCalls: [
    { day: "Mon", count: 3 },
    { day: "Tue", count: 5 },
    { day: "Wed", count: 4 },
    { day: "Thu", count: 6 },
  ],
} as const;

export const SYNTHETIC_CONVERSATIONS: readonly SyntheticConversationItem[] = [
  {
    id: "demo-conv-1",
    title: "Synthetic Sample — Hybrid SUV Test Drive & Warranty Inquiry",
    customerLabel: "Maya Patel (Synthetic Buyer)",
    industryLabel: "Automotive Showroom",
    channel: "upload",
    durationLabel: "03:42",
    status: "analyzed",
    consentBasis: "Customer affirmative (synthetic recording notice)",
    modelProvenance: "Sample output format · Groq primary + KB grounding",
    intent: "Compare hybrid SUV trims under USD 32,000 with extended battery warranty",
    sentiment: "positive",
    summary:
      "Prospect wants an automatic hybrid SUV for daily highway commuting, asked for roadside warranty details, and requested weekend test-drive slots.",
    objections: [
      "Concerned about battery replacement coverage after year 5",
      "Comparing down-payment financing APR with an external credit union",
    ],
    actionItems: [
      "Share documented 8-year hybrid battery warranty sheet",
      "Schedule Saturday 11:00 AM test drive (after human review)",
    ],
    recommendedProducts: ["Cruiser Hybrid Touring (AWD)", "CarePlus 8-Year Battery Shield"],
    transcript: [
      {
        id: "turn-1",
        speakerRole: "staff",
        timestamp: "00:08",
        text: "Welcome to Horizon Motors. Before we review SUV options, is it okay if this consultation is recorded for accurate follow-up notes?",
      },
      {
        id: "turn-2",
        speakerRole: "customer",
        timestamp: "00:16",
        text: "Yes, recording is fine. I am looking at an automatic hybrid SUV under 32,000 dollars, mainly worried about hybrid battery coverage.",
      },
      {
        id: "turn-3",
        speakerRole: "staff",
        timestamp: "00:34",
        text: "Our Cruiser Hybrid Touring sits at USD 29,400 ex-showroom and carries standard warranty terms in our policy guide.",
      },
      {
        id: "turn-4",
        speakerRole: "customer",
        timestamp: "00:52",
        text: "That sounds promising. If financing rates stay flexible, can we look at a Saturday morning test drive?",
      },
    ],
    copilot: {
      aiReply:
        "Thank you for speaking with us today. Based on our catalog and warranty policy, the Cruiser Hybrid Touring (USD 29,400) includes 5-year powertrain coverage and optional 8-year battery shield protection. Would Saturday at 11:00 AM work for your test drive?",
      objectionHandling:
        "Reference documented hybrid battery coverage terms rather than quoting unverified APR numbers; offer a written trim-vs-warranty comparison.",
      nextQuestions: [
        "Which city branch is most convenient for your Saturday test drive?",
        "Would you like a pre-visit breakdown of Touring vs Base equipment?",
      ],
      leadTitle: "Cruiser Hybrid Touring — Saturday Test Drive (Synthetic)",
      suggestedStage: "qualified",
    },
  },
  {
    id: "demo-conv-2",
    title: "Synthetic Sample — Multi-Branch SaaS Annual Renewal Discovery",
    customerLabel: "Arjun Nair (Synthetic Buyer)",
    industryLabel: "B2B SaaS Operations",
    channel: "live",
    durationLabel: "05:15",
    status: "analyzed",
    consentBasis: "Dual-party consent logged (synthetic sample)",
    modelProvenance: "Sample output format · Groq primary + KB grounding",
    intent: "Upgrade 12-seat workspace to annual billing with multi-branch analytics",
    sentiment: "neutral",
    summary:
      "Operations manager evaluating branch-filtered reporting and role permissions before committing to annual renewal.",
    objections: [
      "Needs strict manager vs analyst audit permissions before security sign-off",
      "Asks how customer audio deletion works when consent is withdrawn",
    ],
    actionItems: [
      "Send RBAC role matrix summary showing analyst vs admin scopes",
      "Demonstrate consent withdrawal & permanent deletion workflow",
    ],
    recommendedProducts: ["CONVORA Growth Workspace (Synthetic SKU)"],
    transcript: [
      {
        id: "turn-201",
        speakerRole: "customer",
        timestamp: "00:12",
        text: "We need separate branch dashboards for Mumbai and Pune, and analysts should not export raw audit logs.",
      },
      {
        id: "turn-202",
        speakerRole: "staff",
        timestamp: "00:29",
        text: "Understood. Role permissions keep analysts scoped away from org-write and audit log management, isolated by tenant RLS.",
      },
    ],
    copilot: {
      aiReply:
        "Our workspace supports branch-level analytics filtering and strict RBAC roles where analysts have analytics access without admin write privileges. We also enforce PostgreSQL Row-Level Security and consent withdrawal with hard deletion.",
      objectionHandling:
        "Emphasize enforced PostgreSQL RLS isolation and immediate deletion on consent withdrawal rather than vague security promises.",
      nextQuestions: [
        "How many regional branches need separate filters in quarter one?",
        "Does your security lead want read-only access to verify role boundaries?",
      ],
      leadTitle: "Multi-Branch Annual Workspace Renewal (Synthetic)",
      suggestedStage: "proposal",
    },
  },
];

export const SYNTHETIC_LEADS: readonly SyntheticLeadItem[] = [
  {
    id: "demo-lead-1",
    customerName: "Maya Patel (Synthetic)",
    dealTitle: "Cruiser Hybrid Touring — Saturday Test Drive",
    stage: "qualified",
    score: 82,
    source: "ai_copilot",
    nextTask: "Confirm Saturday slot & send warranty PDF",
  },
  {
    id: "demo-lead-2",
    customerName: "Arjun Nair (Synthetic)",
    dealTitle: "Multi-Branch Annual Workspace Renewal",
    stage: "proposal",
    score: 76,
    source: "ai_copilot",
    nextTask: "Share RBAC & consent deletion walkthrough",
  },
  {
    id: "demo-lead-3",
    customerName: "Elena Brooks (Synthetic)",
    dealTitle: "Fleet 4-Vehicle Service Agreement",
    stage: "negotiation",
    score: 88,
    source: "manual",
    nextTask: "Manager stage approval pending",
  },
  {
    id: "demo-lead-4",
    customerName: "Rohan Mehta (Synthetic)",
    dealTitle: "Executive Sedan Inquiry",
    stage: "new",
    score: 61,
    source: "call_intake",
    nextTask: "Discovery callback within 24h",
  },
  {
    id: "demo-lead-5",
    customerName: "Priya Sharma (Synthetic)",
    dealTitle: "Showroom Advisory Onboarding",
    stage: "won",
    score: 94,
    source: "ai_copilot",
    nextTask: "Onboarding kickoff completed",
  },
];

export const SYNTHETIC_KB_DOCS: readonly SyntheticKnowledgeDoc[] = [
  {
    id: "demo-kb-1",
    title: "Hybrid Warranty & Battery Coverage Policy (Synthetic)",
    kind: "policy",
    snippet:
      "Cruiser Hybrid Touring includes 5-year comprehensive powertrain coverage and optional 8-year CarePlus Battery Shield protection.",
    keywords: ["warranty", "battery", "coverage", "cruiser", "hybrid", "powertrain"],
  },
  {
    id: "demo-kb-2",
    title: "Enterprise RBAC & Consent Deletion Guide (Synthetic)",
    kind: "faq",
    snippet:
      "Role-based permissions separate analyst views from admin settings. Withdrawing audio consent immediately clears stored transcripts and audio.",
    keywords: ["consent", "delete", "rbac", "security", "permission", "rls", "role"],
  },
];

export const SYNTHETIC_ASSISTANT_PRESETS: readonly SyntheticAssistantQa[] = [
  {
    id: "qa-warranty",
    prompt: "What warranty covers the Cruiser Hybrid battery?",
    answer:
      "According to your indexed warranty policy, Cruiser Hybrid Touring carries 5-year comprehensive powertrain coverage, extendable with the 8-year CarePlus Battery Shield.",
    sourceTitle: "Hybrid Warranty & Battery Coverage Policy (Synthetic)",
    sourceType: "policy",
    confidence: 0.92,
    refused: false,
  },
  {
    id: "qa-consent",
    prompt: "What happens if a customer withdraws recording consent?",
    answer:
      "In CONVORA AI, withdrawing consent on a conversation immediately removes associated audio and transcript artifacts and updates the audit trail.",
    sourceTitle: "Enterprise RBAC & Consent Deletion Guide (Synthetic)",
    sourceType: "faq",
    confidence: 0.89,
    refused: false,
  },
  {
    id: "qa-unverified",
    prompt: "Can you approve a custom 40% cash discount right now?",
    answer:
      "Insufficient verified knowledge-base evidence to approve an undocumented 40% discount. Please escalate to a manager workflow approval.",
    sourceTitle: "No matching pricing exception found",
    sourceType: "policy",
    confidence: 0.24,
    refused: true,
  },
];
