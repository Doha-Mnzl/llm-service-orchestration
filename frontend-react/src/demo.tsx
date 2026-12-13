"use client";

import { PromptInput } from "@/components/ui/ai-chat-input";

export default function Demo() {
  return (
    <div className="flex min-h-screen w-full items-center justify-center overflow-hidden"
      style={{backgroundImage: "radial-gradient(125% 125% at 50% 101%, #f55702 10.5%, #f57802 16%, #f58c02 17.5%, #f5aa64 25%, #eeaeca 40%, #cab3d6 65%, #94c9e9 100%)"}}>
      <div className="w-full max-w-lg p-4">
        <PromptInput placeholder="Ask anything…" onSubmit={(message, meta) => console.log("Message Submitted:", message, meta)} />
      </div>
    </div>
  );
}
