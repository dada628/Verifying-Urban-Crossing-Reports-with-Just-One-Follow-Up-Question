import type { Decision } from "./contracts";

export const stateLabels = {
  DIRECT: "可直接派发人工核验",
  ASK: "可补问一句",
  WAIT: "待人工取证",
} as const satisfies Record<Decision["state"], string>;

export type StateLabel = (typeof stateLabels)[Decision["state"]];
