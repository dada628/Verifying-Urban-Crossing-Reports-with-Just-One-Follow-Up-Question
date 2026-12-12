import type { BranchTier, Decision, ReviewInput, VisualCue } from "./contracts";
import type { StateLabel } from "./state-labels";

// Compile-time negative cases. A widening to plain string must fail typecheck.
type Allowed<T, V extends T> = V;

// @ts-expect-error Direct handoff cannot assert removal.
export type RemovalLabel = Allowed<StateLabel, "已确认移除">;
// @ts-expect-error The workflow does not certify closure.
export type ClosedLabel = Allowed<StateLabel, "已核实关闭">;
// @ts-expect-error A visual candidate is never a verified fact.
export type VisualFact = Allowed<VisualCue["source_level"], "VERIFIED_MATERIAL">;
// @ts-expect-error Decision has no final verdict state.
export type FinalState = Allowed<Decision["state"], "CONFIRMED">;
// @ts-expect-error Replies cannot invent a third branch tier.
export type OtherTier = Allowed<BranchTier, "OTHER">;
// @ts-expect-error Every new input must carry a source tag.
export type MissingSource = Allowed<ReviewInput, Omit<ReviewInput, "source_tag">>;
