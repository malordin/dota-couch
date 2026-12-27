"use client";
import { MotionConfig } from "motion/react";
import { useEffect, useState } from "react";
import App from "@/components/App";
import Live from "@/components/Live";

export default function Page() {
  // ?overlay is the narrow window kept over the game: only the chat. The address is known in the browser alone.
  const [overlay, setOverlay] = useState<boolean | null>(null);
  useEffect(() => setOverlay(new URLSearchParams(location.search).has("overlay")), []);
  return (
    <MotionConfig reducedMotion="user">
      {overlay === null ? null : overlay ? (
        <main className="p-3">
          <Live compact />
        </main>
      ) : (
        <App />
      )}
    </MotionConfig>
  );
}
