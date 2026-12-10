import type { Config } from "tailwindcss";

const config: Config = {
  content: ["./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        ink: "#172033",
        muted: "#526070",
        surface: "#FFFFFF",
        line: "#D7DEE8",
        brand: { DEFAULT: "#0F766E", strong: "#115E59", soft: "#CCFBF1" },
        focus: "#F59E0B",
      },
      spacing: { 18: "4.5rem", 22: "5.5rem" },
      fontSize: { display: ["2.25rem", { lineHeight: "1.15", fontWeight: "700" }] },
    },
  },
};
export default config;
