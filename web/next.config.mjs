/** Static export: Starlette serves the files, no Node at runtime. */
export default {
  output: "export",
  devIndicators: false,
  turbopack: { root: import.meta.dirname },
};
