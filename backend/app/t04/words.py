"""Controlled parallel text keyed by approved policy phrases and action units."""
TERMS={
    "OSM node/8373690824 原标注点、相邻过街候选位置与南侧施工区域":
        "Original pin for OSM node/8373690824, nearby crossing candidates and the works area to the south",
    "原报错点及其邻近过街位置":"Original report pin and nearby crossings",
    "原标注点与沿街邻近位置":"Map pin and nearby locations along the street",
    "原标注位置与南侧人行道":"Map pin and pavement to the south",
    "路口与退后设置的过街点":"Junction and the crossing set back from it",
    "Avenue Road 与 Outer Circle 交叉口":"Junction of Avenue Road and Outer Circle",
    "高校北门西侧原标注点":"Original pin west of the north campus gate",
    "地铁 3 号口南侧及标注点以东 30 米内":"South of metro exit 3 and up to 30 m east of the pin",
    "附近同一设施是否存在":"Whether the same facility is present nearby",
    "施工变化是否临时或持续":"Whether the changes during works will persist",
    "报料者的观察范围":"Area actually checked by the reporter",
    "设施是否移位":"Whether the facility moved",
    "施工期限":"Duration of the works",
    "过街设施是否仍在使用":"Whether the crossing remains in use",
    "实际偏移距离":"Actual offset",
    "过街设施是否存在":"Whether there is a crossing",
    "斑马线是否移位":"Whether the zebra crossing moved",
    "原点与东侧的可见范围":"Visibility at the pin and to the east",
    "现场设施是否仍在使用":"Whether the facility is still in use",
    "施工结束后的永久过街样态":"Permanent crossing layout after the works",
    "可到场的 OSM 编辑者":"OSM contributor able to visit the site",
    "现场巡检员":"Field inspector",
    "路面可见残留白色条纹，标线用途待核":"White stripe remnants are visible. Verify what they mark.",
    "脚手架及围挡遮住近端部分路面":"Scaffolding and barriers obscure part of the near side.",
    "沿路口两侧查找同一过街设施，标注方位、偏移距离或可回查地标":"Search both sides of the junction for the same crossing. Record direction, offset or a reference landmark.",
    "到指定路口核对是否有人行过街设施并记录位置和覆盖范围":"Check the specified junction for a pedestrian crossing and record its position and the area covered.",
    "到原点核对残留条纹与过街设施的对应关系":"Check whether the remaining stripes at the pin belong to a crossing.",
}
STEPS={
 "L0":("检查原标注点 5 米内的过街设施，记录其位置与状态。","Check within 5 m of the pin and record the crossing location and condition."),
 "LN":("在标注点外大于 5 米至 30 米内查找同一设施，记录实际覆盖范围。","Search for the same crossing more than 5 m and up to 30 m from the pin. Record the area covered."),
 "east":("仅在标注点以东 30 米内查找同一设施，标出已查和未查路段。","Search only within 30 m east of the pin. Mark checked and unchecked stretches."),
 "T":("从安全位置记录施工、临时行人通道、围挡和视线盲区，注明未查区域。","From a safe position record works, temporary pedestrian paths, barriers, blind spots and unchecked areas."),
 "R":("复核原图是否误录，对照历史位置和施工前后变化，区分临时改道与长期变化。","Check for an original mapping error. Compare past locations and changes during works. Distinguish temporary diversions from lasting changes."),
}
GRADES={
 "LOCATED":("按回复位置优先复查同一设施，已核销邻近查找 LN。","Prioritise checking the same facility at the reported position. Nearby search LN is discharged."),
 "BOUNDED_NEGATIVE":("仅在回复明确覆盖且无遮挡范围记录未见，已核销 LN，仍需复核原点。","Record non-observation only in the fully visible area checked. LN is discharged. Recheck the pin."),
 "PARTIAL":("只采信实际看清的范围，遮挡及未查区域仍需核验。","Use only the visible portion. Recheck blocked and unchecked areas."),
 "WEAK_NEGATIVE":("未见范围不明，保留全部核验。","Unbounded non-observation. Keep all checks."),
 "WRONG_OBJECT":("答复指向另一设施，保留全部核验。","The reply concerns another facility. Keep all checks."),
 "CONFLICT":("证据矛盾，保留全部核验。","Conflicting evidence. Keep all checks."),
 "DATE_ONLY":("仅有日期，仍缺位置依据。","Date only. Location evidence is missing."),
 "UNKNOWN":("依据不足，交由人工复核。","Insufficient evidence. Review manually."),
 "NO_REPLY":("未获回复，保留全部核验。","No reply. Keep all checks."),
}
STATUS={
 "ASK":("联系报料者前先人工核对对象和范围，唯一补问尚未发送。","Check the object and area before contacting the reporter. The single question is unsent."),
 "WAIT":("等待人工核验，不再追问。","Await manual verification. No further question."),
 "DIRECT":("交由现场人员核验，不发问。","Proceed to field verification without a question."),
 "PRIORITIZED":("优先人工复核，不再追问。","Priority manual review. No further question."),
}
CHECK=("逐处记录坐标或路口侧、观察日期、设施状态、施工遮挡和可见范围。未查区域单独标明，不能据此判定设施不存在。",
       "For each site record coordinates or junction side, date, facility condition, works, obstructions and visibility. Mark unchecked areas separately. They do not establish absence.")
REOPEN=[("取得可定位且有日期的现场记录后复核。遮挡未消除时，约定视线恢复后的复查时间。",
         "Reopen with dated, locatable field evidence. If visibility remains limited, schedule a revisit when it clears."),
        ("有日期和位置记录后复核。仍有遮挡则约定视线恢复后的复查时间。",
         "Recheck once the date and location are recorded. If blocked, arrange a return when visibility improves.")]
