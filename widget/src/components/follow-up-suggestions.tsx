import { AuiIf, ThreadPrimitive, useAuiState, type ThreadSuggestion } from "@assistant-ui/react";
import type { HttpAgent } from "@ag-ui/client";
import { useEffect, useState } from "react";
import { z } from "zod";

const suggestionsSchema = z.object({
  suggestions: z
    .array(
      z.object({
        title: z.string().trim().min(1).max(32),
        prompt: z.string().trim().min(1).max(500),
      }),
    )
    .max(5),
});

export function readFollowUpSuggestions(value: unknown): ThreadSuggestion[] | null {
  const result = suggestionsSchema.safeParse(value);
  return result.success ? result.data.suggestions : null;
}

export function useFollowUpSuggestions(agent: HttpAgent) {
  const [suggestions, setSuggestions] = useState<ThreadSuggestion[]>([]);

  useEffect(() => {
    setSuggestions([]);
    const subscription = agent.subscribe({
      onRunStartedEvent: () => setSuggestions([]),
      onCustomEvent: ({ event }) => {
        if (event.name !== "follow_up_suggestions") return;
        const next = readFollowUpSuggestions(event.value);
        if (next) setSuggestions(next);
      },
    });
    return () => subscription.unsubscribe();
  }, [agent]);

  return suggestions;
}

// https://www.assistant-ui.com/docs/guides/suggestions#rendering-runtime-suggestions
export function FollowUpSuggestions() {
  const suggestions = useAuiState((s) => s.thread.suggestions);
  return (
    <AuiIf condition={(s) => !s.thread.isEmpty && !s.thread.isRunning}>
      <div className="assistant-suggestions">
        {suggestions.map((suggestion, index) => (
          <ThreadPrimitive.Suggestion
            key={index}
            className="assistant-suggestion"
            prompt={suggestion.prompt}
            send
          >
            {suggestion.title ?? suggestion.prompt}
          </ThreadPrimitive.Suggestion>
        ))}
      </div>
    </AuiIf>
  );
}
