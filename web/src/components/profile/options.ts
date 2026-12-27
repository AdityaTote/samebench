export const languages = [
  ["en-IN", "English (India)"],
  ["hi-IN", "हिन्दी"],
  ["mr-IN", "मराठी"],
] as const;

export const teaching = [
  {
    key: "depth",
    label: "Depth",
    options: [
      ["introductory", "Start with the basics"],
      ["intermediate", "Build on what I know"],
      ["advanced", "Go into detail"],
    ],
  },
  {
    key: "pace",
    label: "Pace",
    options: [
      ["slow", "Take it slowly"],
      ["normal", "Steady"],
      ["fast", "Move quickly"],
    ],
  },
  {
    key: "examples",
    label: "Examples",
    options: [
      ["practical", "Practical examples"],
      ["conceptual", "Conceptual examples"],
      ["mixed", "A mix of both"],
    ],
  },
] as const;
