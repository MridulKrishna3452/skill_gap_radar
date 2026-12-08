export type Budget = {
  messages_used: number;
  messages_limit: number;
  messages_remaining: number;
  tokens_used: number;
  tokens_limit: number;
  tokens_remaining: number;
  resets_at: string;
};

export type Consent = { active: boolean; granted_at: string | null; scope: string; description: string };

export type AssistantStatus = {
  available: boolean;
  reason: "not_configured" | null;
  model: string | null;
  consent: Consent;
  budget: Budget;
  notice: string;
};

export type Citation = {
  n: number;
  source_type: string;
  title: string;
  url: string | null;
  excerpt: string;
};

export type MessageStatus = "complete" | "streaming" | "cancelled" | "error";

export type ChatMessage = {
  id: string;
  role: "user" | "assistant";
  content: string;
  status: MessageStatus;
  error_code?: string | null;
  citations: Citation[];
  withheld_sentences: number;
  used_personal_context: boolean;
  created_at: string;
  /** Lookups made while this reply was being written (names only). */
  tools?: string[];
  /** Shown when this reply failed before any text arrived. */
  error_text?: string;
};

export type SessionSummary = { id: string; created_at: string; updated_at: string; preview: string | null };
export type SessionDetail = SessionSummary & { messages: ChatMessage[] };

export type DoneEvent = {
  message_id: string;
  citations: Citation[];
  withheld: number;
  used_personal_context: boolean;
  tools: Array<{ name: string; status: string }>;
  budget: Budget;
};
