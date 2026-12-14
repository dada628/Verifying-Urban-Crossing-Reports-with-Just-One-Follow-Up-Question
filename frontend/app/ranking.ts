import {matrixRules,rankRules,configHash,t02Rules,type ActionPlan,type Score,type T02View} from "../src/types/contracts";

const same=(x:unknown,y:unknown)=>JSON.stringify(x)===JSON.stringify(y);
const {catalogs,rules}=rankRules;

function validScore(s:Score,a:ActionPlan) {
  const cat=catalogs[s.catalog_id as keyof typeof catalogs];
  // The raw multiset can be shuffled. Only its projection and signed rows have canonical order.
  if (!cat || cat.missing_fact!==s.missing_fact || !s.fallback_safe ||
      !Array.isArray(s.normalized_from_order)) return false;
  const units=new Set(s.normalized_from_order);
  if (units.size!==a.lines.length || !a.lines.every(x=>units.has(x.action))) return false;
  const requirements=rules.requirements[cat.missing_fact];
  const branches=[...cat.INFORMATIVE,...cat.DEGRADED_FALLBACK];
  if (!same(s.difficulty_features,requirements) ||
      s.difficulty!==requirements.reduce((sum,k)=>sum+rules.difficulty[k],0) ||
      !same(s.branch_matrix.map(row=>row.branch_id),branches)) return false;
  const gains:number[]=[];
  for (const [i,row] of s.branch_matrix.entries()) {
    const fallback=i>=cat.INFORMATIVE.length;
    const drop=fallback?null:rules.discharge[row.branch_id as keyof typeof rules.discharge];
    const expected=a.lines.filter(item=>item.action!==drop);
    const cost=expected.reduce((v,item)=>v+item.cost,0);
    const meta=matrixRules.branches[row.branch_id as keyof typeof matrixRules.branches];
    if (!meta || row.name!==meta.name || row.condition!==meta.condition || row.strategy!==meta.strategy ||
        row.matrix_version!==matrixRules.version || row.rule_version!==matrixRules.rule_version ||
        row.question_id!==s.question_id || row.catalog_id!==s.catalog_id ||
        !same(row.evidence_refs,s.evidence_refs) || row.total_cost!==a.total_cost ||
        !same(row.full_actions,a.lines.map(x=>x.action)) || row.tier!==(fallback?"DEGRADED_FALLBACK":"INFORMATIVE") ||
        row.handler!==(fallback?"retain_all":"project") ||
        !same(row.remaining_actions,expected.map(x=>x.action)) ||
        row.remaining_cost!==cost || row.gain!==a.total_cost-cost) return false;
    if (!fallback) gains.push(row.gain);
  }
  return gains.length>0 && s.min_informative_gain===Math.min(...gains) &&
    s.reason===(s.min_informative_gain>=1?"QUALIFIED":"NO_INFORMATIVE_GAIN");
}

export function matchesRanking(a:ActionPlan,t:T02View) {
  const rank=a.ranking;
  if (!rank || rank.matrix_version!==matrixRules.version || rank.input_fingerprint!==a.input_fingerprint || rank.note_id!==a.note_id ||
      rank.cutoff_utc!==a.cutoff_utc || rank.source_tag!==t.gate.source_tag ||
      rank.action_sha256!==configHash || rank.catalog_sha256!==t02Rules.digest ||
      rank.config_sha256!==rankRules.digest || rank.rule_version!==rules.version ||
      rank.state!==a.state || rank.total_cost!==a.total_cost || rank.gate!==t.gate.reason ||
      rank.asked_count!==t.gate.asked_count || !same(rank.full_actions,a.lines.map(x=>x.action)) ||
      rank.scores.length!==t.candidates.length || !/^sha256:[a-f0-9]{64}$/.test(rank.candidate_hash)) return false;
  const ids=rank.scores.map(s=>s.question_id);
  if (ids.includes("q_date") || new Set(ids).size!==ids.length || !rank.scores.every(s=>validScore(s,a) &&
        same(s.normalized_from_order,rank.scores[0].normalized_from_order) &&
      t.candidates.some(q=>q.question_id===s.question_id && q.catalog_id===s.catalog_id &&
        q.missing_fact===s.missing_fact && same(q.evidence_refs,s.evidence_refs)))) return false;
  const order=rank.scores.filter(s=>s.reason==="QUALIFIED").sort((x,y)=>
    y.min_informative_gain-x.min_informative_gain || x.difficulty-y.difficulty ||
    (x.question_id<y.question_id?-1:1)).map(s=>s.question_id);
  const winner=rank.scores.find(s=>s.question_id===rank.winner);
  const control=rank.source_tag==="SYNTHETIC_DRILL" && winner?.missing_fact==="nearby_identity_location";
  const reason=rank.gate!=="ELIGIBLE"?rank.gate:winner?"SELECTED":ids.length?"NO_INFORMATIVE_GAIN":"NO_VALID_CANDIDATE";
  return same(order,rank.order) && rank.winner===(order[0]??null) && !!winner===(a.state==="ASK") &&
    reason===rank.reason && rank.diagnostic.length===Number(control) &&
    rank.diagnostic.every(s=>s.question_id==="q_date" && s.missing_fact==="observation_date" &&
      same(s.evidence_refs,winner?.evidence_refs) && validScore(s,a));
}
