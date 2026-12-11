import { ArrowUp, MessageSquareText } from "lucide-react";
import { type FormEvent, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { sendChatMessageStream } from "../../services/jarvis-api";
import { useJarvisStore } from "../../stores/use-jarvis-store";
import { Panel } from "../ui/Panel";

export function ChatPanel({ full = false }: { full?: boolean }) {
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const messages = useJarvisStore((state) => state.messages);
  const addMessage = useJarvisStore((state) => state.addMessage);
  const updateMessage = useJarvisStore((state) => state.updateMessage);
  const setMode = useJarvisStore((state) => state.setReactorMode);
  const interruptReactor = useJarvisStore((state) => state.interruptReactor);

  // Hold cancel reference so we can abort in-flight streams
  const cancelRef = useRef<(() => void) | null>(null);
  const sessionRef = useRef<string | undefined>(undefined);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const text = input.trim();
    if (!text || sending) return;

    // Add user message to store
    const userId = crypto.randomUUID();
    addMessage({
      id: userId,
      role: "user",
      content: text,
      createdAt: new Date().toISOString(),
      status: "sent",
    });

    setInput("");
    setSending(true);
    setMode("thinking");

    // Placeholder assistant message that will grow token by token
    const responseId = crypto.randomUUID();
    addMessage({
      id: responseId,
      role: "assistant",
      content: "",
      createdAt: new Date().toISOString(),
      status: "sending",
    });

    let accumulated = "";

    const abort = sendChatMessageStream(text, {
      onChunk: (chunk) => {
        accumulated += chunk;
        updateMessage(responseId, { content: accumulated, status: "sending" });
      },
      onDone: (sessionId) => {
        sessionRef.current = sessionId || sessionRef.current;
        updateMessage(responseId, {
          content: accumulated || "No response received.",
          status: "sent",
          // Store session_id in metadata for event correlation
          metadata: { sessionId },
        } as any);
        setSending(false);
        cancelRef.current = null;
        setMode("idle");
      },
      onError: (error) => {
        const noModel = error === "Live intelligence unavailable: no eligible model is authorized for this request.";
        updateMessage(responseId, {
          content: noModel ? error : "I couldn't complete that request. Try again or check Settings → Diagnostics.",
          status: "error",
        });
        setSending(false);
        cancelRef.current = null;
        setMode("error");
      },
    }, { session_id: sessionRef.current });
    cancelRef.current = () => {
      abort();
      updateMessage(responseId, { content: accumulated || 'Reply interrupted.', status: 'sent' });
    };
  };

  const cancel = () => {
    if (!cancelRef.current) return;
    cancelRef.current();
    cancelRef.current = null;
    setSending(false);
    setMode("idle");
    interruptReactor();
  };

  const displayMessages = messages.slice(full ? -30 : -3);

  return (
    <Panel
      title="Conversation"
      icon={<MessageSquareText size={15} />}
      className={`chat-panel${full ? " chat-full" : ""}`}
    >
      <div className="chat-messages" aria-live="polite">
        {displayMessages.length === 0 && <p className="panel-empty">No messages yet.</p>}
        {displayMessages.map((message) => (
          <article
            key={message.id}
            className={`chat-message ${message.role} ${message.status ?? ""}`}
          >
            <div className="chat-avatar" aria-hidden="true">
              {message.role === "user" ? "U" : "J"}
            </div>
            <div>
              <span>{message.role === "user" ? "You" : "JARVIS"}</span>
              {message.role === "assistant" ? (
                <div className="chat-markdown">
                  <ReactMarkdown remarkPlugins={[remarkGfm]}>
                    {message.content}
                  </ReactMarkdown>
                  {message.status === "sending" && (
                    <span className="typing-cursor" aria-hidden="true" />
                  )}
                </div>
              ) : (
                <p>{message.content}</p>
              )}
            </div>
          </article>
        ))}
      </div>
      <form className="chat-composer" onSubmit={submit}>
        <label>
          <span className="sr-only">Message JARVIS</span>
          <input
            id="chat-input"
            value={input}
            onChange={(event) => setInput(event.target.value)}
            placeholder="Type a command…"
            disabled={sending}
          />
        </label>
        {sending ? (
          <button
            className="send-button cancel"
            type="button"
            onClick={cancel}
            aria-label="Cancel reply"
          >
            ✕
          </button>
        ) : (
          <button
            className="send-button"
            type="submit"
            disabled={!input.trim()}
            aria-label="Send message"
          >
            <ArrowUp size={16} />
          </button>
        )}
      </form>
    </Panel>
  );
}
