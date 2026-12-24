// pi extension: lets the model search the web with OpenAI's own hosted tool, on the same ChatGPT login.
export default function (pi: any) {
  pi.on("before_provider_request", (event: any) =>
    // Only the Responses API (what ChatGPT speaks) has this tool; its requests carry `input`.
    event.payload?.input
      ? { ...event.payload, tools: [...(event.payload.tools ?? []), { type: "web_search" }] }
      : undefined,
  );
}
