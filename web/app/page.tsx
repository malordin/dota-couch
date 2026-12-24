"use client";
import { MotionConfig } from "motion/react";
import App from "@/components/App";

export default function Page() {
  return (
    <MotionConfig reducedMotion="user">
      <App />
    </MotionConfig>
  );
}
