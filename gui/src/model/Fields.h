//
//  TFSimGUI - property tables. Every editable value is one attribute of the tfsim XML (format version 2).
//  sub is the path of the element that holds the attribute, relative to the element the editor is bound to.
//  Add a row here to show a new attribute in the property pane; nothing else has to change.
//
#pragma once
#include <cstddef>

//BoolCombo: a boolean attribute shown as a combo of two items (index 0 = false, 1 = true), for example
//the CT model "linear|hysteresis" stored as use="false|true"
//VecHV, VecLV, VecClock: the three parts of the vector group attribute connection="YNd5"
enum class FK : unsigned char {Group = 0, Real, Int, Str, Bool, Combo, BoolCombo, VecHV, VecLV, VecClock, ReadOnly};

struct Field
{
    FK kind;
    const char* label;   //label or translation id (group title for FK::Group)
    const char* sub;     //relative element path ("" = bound element)
    const char* attr;    //attribute name
    const char* combo;   //'|' separated items for FK::Combo
    double def;          //value shown when the attribute is missing
    int dec;             //decimals shown (-1 = default)
};

#define F_GRP(t) {FK::Group, t, "", "", nullptr, 0, -1}
#define F_R(l, s, a, d) {FK::Real, l, s, a, nullptr, d, -1}
#define F_I(l, s, a, d) {FK::Int, l, s, a, nullptr, d, 0}
#define F_S(l, s, a) {FK::Str, l, s, a, nullptr, 0, -1}
#define F_B(l, s, a, d) {FK::Bool, l, s, a, nullptr, d, -1}
#define F_C(l, s, a, items) {FK::Combo, l, s, a, items, 0, -1}
#define F_RO(l, s, a) {FK::ReadOnly, l, s, a, nullptr, 0, -1}
#define F_BC(l, s, a, items) {FK::BoolCombo, l, s, a, items, 0, -1}
#define F_VEC(l, k, items) {k, l, "", "connection", items, 0, -1}

static const char* const SOLVER_LIST = "gl2|gl4|gl6|radau3|radau5|liiia2|liiia4|liiia6|liiib2|liiib4|liiib6|liiic2|liiic4|liiic6";
static const char* const FAULT_LIST = "A-G|B-G|C-G|AB|BC|CA|AB-G|BC-G|CA-G|ABC|ABC-G";
static const char* const NEUTRAL_LIST = "solid|isolated|impedance|petersen";

//pi equivalent of a source chain (bound to its <Pi> element), between the transformer and the switch.
//Series impedance and total shunt susceptance per sequence. A passive pi has equal positive and negative
//sequence data, so sequence 1 also gives sequence 2.
static const Field g_piFields[] = {
    F_GRP("grpPi"),
    F_BC("piModel", "", "use", "none|pi section"),
    F_GRP("grpPiSeq12"),
    F_R("piR1", "", "R1", 0.35), F_R("piX1", "", "X1", 2.9), F_R("piB1", "", "B1_uS", 40),
    F_GRP("grpPiSeq0"),
    F_R("piR0", "", "R0", 2.8), F_R("piX0", "", "X0", 9.7), F_R("piB0", "", "B0_uS", 25),
};

//transformer of a source chain (bound to its <Transformer> element)
static const Field g_transformerFields[] = {
    F_GRP("grpXfmr"),
    F_R("kV_hv", "", "kV_hv", 220),
    F_R("kV_lv", "", "kV_lv", 6),
    F_R("S_MVA", "", "S_MVA", 100),
    F_GRP("grpVecGroup"),
    F_VEC("hvWinding", FK::VecHV, "YN|Y|D"),
    F_VEC("lvWinding", FK::VecLV, "yn|y|d"),
    F_VEC("clock", FK::VecClock, nullptr),
    F_GRP("grpXfmrSeq1"),
    F_R("uk_pct", "", "uk_pct", 12),
    F_R("i0_pct", "", "i0_pct", 0.5),
    F_R("Pcu_pct", "", "Pcu_pct", 0.4),
    F_R("Pcu_kW", "", "Pcu_kW", 0),
    F_R("Pfe_kW", "", "Pfe_kW", 0),
    F_GRP("grpXfmrSeq0"),
    F_R("uk0_pct", "", "uk0_pct", 0),
    F_R("i0_0_pct", "", "i0_0_pct", 0),
    F_R("Pcu0_kW", "", "Pcu0_kW", 0),
    F_R("Pfe0_kW", "", "Pfe0_kW", 0),
    F_GRP("grpXfmrN"),
    F_C("nSide", "Neutral", "side", "hv|lv"),
    F_C("nType", "Neutral", "type", NEUTRAL_LIST),
    F_R("Rn", "Neutral", "Rn", 0),
    F_R("Xn", "Neutral", "Xn", 0),
    F_R("detuning_pct", "Neutral", "detuning_pct", 10),
    F_R("Q", "Neutral", "Q", 50),
    F_R("share", "Neutral", "share", 0.5),
    F_GRP("grpXfmrHyst"),
    F_B("ctlUse", "Hysteresis", "use", 0),   //Jiles-Atherton core
    F_R("Ms_Apm", "Hysteresis", "Ms_Apm", 1.6e6),
    F_R("a_Apm", "Hysteresis", "a_Apm", 60),
    F_R("k_Apm", "Hysteresis", "k_Apm", 40),
    F_R("ja_c", "Hysteresis", "c", 0.2),
    F_R("ja_alpha", "Hysteresis", "alpha", 1e-4),
    F_R("B_rated_T", "Hysteresis", "B_rated_T", 1.5),
    F_S("residual_B_T", "Hysteresis", "residual_B_T"),
};

//DC source of an IBR (bound to its <DC> element)
static const Field g_dcFields[] = {
    F_GRP("grpDC"),
    F_C("dcSource", "", "source", "battery|dc_generator|pv"),
    F_S("dcChemistry", "", "chemistry"),
    F_R("capacity_MWh", "", "capacity_MWh", 0),
    F_R("soc_pct", "", "soc_pct", 100),
    F_R("soc_min_pct", "", "soc_min_pct", 0),
    F_R("V_nom_V", "", "V_nom_V", 1200),
    F_R("V_min_V", "", "V_min_V", 1100),
    F_R("V_max_V", "", "V_max_V", 1350),
};

static const Field g_generatorFields[] = {
    F_GRP("grpGen"),
    F_RO("id", "", "id"),
    F_RO("side", "", "side"),
    F_R("kV_ll", "", "kV_ll", 6),
    F_R("S_MVA", "", "S_MVA", 200),
    F_C("busType", "", "bus_type", "SLACK|PV"),
    F_R("V_pu", "", "V_pu", 1),
    F_R("angle_deg", "", "angle_deg", 0),
    F_R("P_MW", "", "P_MW", 0),
    F_GRP("grpImp"),
    F_R("R1", "Impedance", "R1", 0), F_R("X1", "Impedance", "X1", 0),
    F_R("R2", "Impedance", "R2", 0), F_R("X2", "Impedance", "X2", 0),
    F_R("R0", "Impedance", "R0", 0), F_R("X0", "Impedance", "X0", 0),
    F_GRP("grpStatorN"),
    F_B("grounded", "Neutral", "grounded", 1),
    F_R("Rn", "Neutral", "Rn", 0), F_R("Xn", "Neutral", "Xn", 0),
    F_GRP("grpMachine"),
    F_C("machineModel", "Machine", "model", "classical|fourth|sixth|genrou"),
    F_R("H_s", "Machine", "H", 4), F_R("D_pu", "Machine", "D", 0),
    F_R("Xd", "Machine", "Xd", 1.8), F_R("Xq", "Machine", "Xq", 1.7),
    F_R("Xdp", "Machine", "Xdp", 0.4), F_R("Xqp", "Machine", "Xqp", 0.6), F_R("Xl", "Machine", "Xl", 0.15),
    F_R("Tdo_p", "Machine", "Tdo_p", 8), F_R("Tqo_p", "Machine", "Tqo_p", 0.4),
    F_R("Tdo_pp", "Machine", "Tdo_pp", 0.03), F_R("Tqo_pp", "Machine", "Tqo_pp", 0.05),
    F_R("S10", "Machine", "S10", 0), F_R("S12", "Machine", "S12", 0),
};

static const Field g_ibrFields[] = {
    F_GRP("grpIBR"),
    F_RO("id", "", "id"),
    F_RO("side", "", "side"),
    F_R("kV_ll", "", "kV_ll", 0.69),
    F_R("S_MVA", "", "S_MVA", 50),
    F_C("ibrMode", "", "mode", "gfl|gfm|vsm"),
    F_R("P_MW", "", "P_MW", 0),
    F_R("Q_MVar", "", "Q_MVar", 0),
    F_R("V_pu", "", "V_pu", 1),
    F_GRP("grpControl"),
    F_R("Imax_pu", "Control", "Imax_pu", 1.2),
    F_R("ctl_alpha", "Control", "alpha", 1000),
    F_R("ff", "Control", "ff", 1),
    F_R("pll_hz", "Control", "pll_hz", 20),
    F_R("tau_v_ms", "Control", "tau_v_ms", 5),
    F_R("k_frt", "Control", "k_frt", 2),
    F_R("v_db", "Control", "v_db", 0.9),
    F_R("mp_pu", "Control", "mp_pu", 0.01),
    F_R("nq_pu", "Control", "nq_pu", 0.05),
    F_R("tau_pq_ms", "Control", "tau_pq_ms", 20),
    F_R("Rv_pu", "Control", "Rv_pu", 1),
    F_R("tau_ff_ms", "Control", "tau_ff_ms", 0),
    F_R("tau_meas_ms", "Control", "tau_meas_ms", 0),
    F_B("neg_seq", "Control", "neg_seq", 0),
    F_R("i_neg_ref_pu", "Control", "i_neg_ref_pu", 0),
    F_R("Vdc", "Control", "Vdc", 0),
    F_GRP("grpFilter"),
    F_R("R1", "Filter", "R1", 0), F_R("X1", "Filter", "X1", 0),
};

static const Field g_loadFields[] = {
    F_GRP("grpLoad"),
    F_RO("id", "", "id"),
    F_RO("side", "", "side"),
    F_R("kV_ll", "", "kV_ll", 20),
    F_R("P_MW", "", "P_MW", 0),
    F_R("Q_MVar", "", "Q_MVar", 0),
    F_C("loadModel", "", "model", "admittance|square|zip"),
    F_R("period_s", "", "period_s", 10),
    F_R("dy_pu", "", "dy_pu", 0.5),
    F_R("t_start_ms", "", "t_start_ms", 0),
    F_GRP("grpZIP"),
    F_R("aZ", "", "aZ", 1), F_R("aI", "", "aI", 0), F_R("aP", "", "aP", 0),
};

static const Field g_lineFields[] = {
    F_GRP("grpLine"),
    F_RO("id", "", "id"),
    F_R("kV_ll", "", "kV_ll", 220),
    F_R("length_km", "", "length_km", 200),
    F_C("lineModel", "", "model", "sequence|phase|geometry"),
    F_B("transposed", "", "transposed", 1),
    F_R("rho_earth", "", "rho_earth", 100),
    F_GRP("grpSeq1"),
    F_R("R_ohm_km", "Sequence1", "R", 0), F_R("L_H_km", "Sequence1", "L", 0),
    F_R("G_S_km", "Sequence1", "G", 0), F_R("C_F_km", "Sequence1", "C", 0),
    F_GRP("grpSeq0"),
    F_R("R_ohm_km", "Sequence0", "R", 0), F_R("L_H_km", "Sequence0", "L", 0),
    F_R("G_S_km", "Sequence0", "G", 0), F_R("C_F_km", "Sequence0", "C", 0),
    F_GRP("grpFD"),
    F_BC("fdModel", "FrequencyDependence", "use", "constant|frequency dependent"),
    F_R("f_min_hz", "FrequencyDependence", "f_min_hz", 20),
    F_R("f_max_hz", "FrequencyDependence", "f_max_hz", 1e5),
    F_I("n_poles", "FrequencyDependence", "n_poles", 10),
};

static const Field g_faultFields[] = {
    F_GRP("grpFault"),
    F_C("faultType", "", "type", FAULT_LIST),
    F_R("location_km", "", "location_km", 38),
    F_GRP("grpFaultR"),
    F_RO("switch", "Resistor", "id"),
    F_R("R_ohm", "Resistor", "R_ohm", 4),
    F_R("ignite_kV", "Resistor/Hysteresis", "ignite_kV", 0),
    F_R("extinguish_A", "Resistor/Hysteresis", "extinguish_A", 0),
    F_R("reignite_kV", "Resistor/Hysteresis", "reignite_kV", 0),
    F_R("recovery_kV_ms", "Resistor/Hysteresis", "recovery_kV_per_ms", 0),
    F_GRP("grpFaultArc"),
    F_RO("switch", "Arc", "id"),
    F_C("arcModel", "Arc", "model", "mayr|cassie|schwarz|kizilcay"),
    F_R("g0_S", "Arc", "g0_S", 20),
    F_R("g_min_S", "Arc", "g_min_S", 1e-4),
    F_R("Ra_ohm", "Arc", "Ra_ohm", 0),
    F_R("tau_s", "Arc", "tau_s", 1e-4),
    F_R("P0_W", "Arc", "P0_W", 0),
    F_R("U0_V", "Arc", "U0_V", 0),
    F_R("beta", "Arc", "beta", 0),
    F_R("u0_V_m", "Arc", "u0_V_per_m", 900),
    F_R("r0_ohm_m", "Arc", "r0_ohm_per_m", 0.04),
    F_R("l0_m", "Arc", "l0_m", 2),
    F_R("alpha", "Arc", "alpha", 0),
    F_R("v_el_m_s", "Arc", "v_el_m_per_s", 0),
    F_R("ignite_kV", "Arc/Hysteresis", "ignite_kV", 0),
    F_R("extinguish_A", "Arc/Hysteresis", "extinguish_A", 0),
    F_R("reignite_kV", "Arc/Hysteresis", "reignite_kV", 20),
    F_R("recovery_kV_ms", "Arc/Hysteresis", "recovery_kV_per_ms", 5),
};

static const Field g_seriesCompFields[] = {
    F_GRP("grpSC"),
    F_BC("scInstalled", "", "use", "none|installed"),
    F_R("position_km", "", "position_km", 100),
    F_R("degree_pct", "", "degree_pct", 40),
    F_R("C_uF", "", "C_uF", 0),
    F_R("I_rated_A", "", "I_rated_A", 1500),
    F_R("k_prot", "", "k_prot", 2.3),
    F_GRP("grpMOV"),
    F_R("V_ref_kV_peak", "", "V_ref_kV_peak", 0),
    F_R("I_ref_A", "", "I_ref_A", 1500),
    F_R("alpha", "", "alpha", 25),
    F_R("E_max_kJ", "", "E_max_kJ", 30000),
    F_GRP("grpGap"),
    F_B("gapUse", "", "gap_use", 1),
    F_R("gap_V_kV_peak", "", "gap_V_kV_peak", 0),
    F_R("gap_delay_ms", "", "gap_delay_ms", 1),
    F_R("R_bypass_ohm", "", "R_bypass_ohm", 0.05),
    F_R("reinsert_ms", "", "reinsert_ms", 0),
};

static const Field g_arresterFields[] = {
    F_GRP("grpArr"),
    F_RO("side", "", "side"),
    F_BC("arrInstalled", "", "use", "none|installed"),
    F_R("V_ref_kV_peak", "", "V_ref_kV_peak", 450),
    F_R("I_ref_A", "", "I_ref_A", 10000),
    F_R("alpha", "", "alpha", 30),
};

//General settings: bound to the root element <TFSim>
static const Field g_generalFields[] = {
    F_GRP("grpSim"),
    F_C("solver", "Simulation", "solver", SOLVER_LIST),
    F_C("startupSolver", "Simulation", "startup_solver", SOLVER_LIST),
    F_I("startupSteps", "Simulation", "startup_steps", 6),
    F_R("duration_ms", "Simulation", "duration_ms", 200),
    F_R("dt_us", "Simulation", "dt_us", 2.5),
    F_R("dx_km", "Simulation", "dx_km", 0.5),
    F_R("control_Ts_us", "Simulation", "control_Ts_us", 100),
    F_GRP("grpFault"),
    F_C("faultType", "Fault", "type", FAULT_LIST),
    F_R("location_km", "Fault", "location_km", 38),
    F_R("R_ohm", "Fault/Resistor", "R_ohm", 4),
    F_GRP("grpSystem"),
    F_R("frequency_hz", "System", "frequency_hz", 50),
    F_R("base_MVA", "System", "base_MVA", 100),
    F_GRP("grpAcqShared"),
    F_R("fs_hz", "Acquisition", "sample_rate_hz", 14000),
    F_I("bits", "Acquisition", "bits_per_sample", 24),
    F_C("aaMode", "Acquisition", "aa_mode", "zerophase|causal|none"),
    F_R("aaRatio", "Acquisition", "aa_cutoff_ratio", 0.25),
    F_R("vFullScale", "Acquisition", "voltage_fullscale_peak_V", 0),
    F_R("iFullScale", "Acquisition", "current_fullscale_peak_A", 0),
    F_R("headroom", "Acquisition", "fullscale_headroom", 1.2),
    F_C("ctFormat", "Acquisition", "format", "auto|ascii|binary|binary32|float32"),
};

//IED at a line terminal: anti alias filter and A/D converter in <Acquisition side=".." use="true">.
//With use="false" (or no such block) tfsim uses the shared <Acquisition> of the General settings;
//attributes left out fall back to the shared block.
static const Field g_iedFields[] = {
    F_GRP("grpIED"),
    F_RO("side", "", "side"),
    F_BC("ownAcq", "", "use", "shared|own"),
    F_GRP("grpAA"),
    F_C("aaMode", "", "aa_mode", "zerophase|causal|none"),
    F_R("aaRatio", "", "aa_cutoff_ratio", 0.25),
    F_GRP("grpAD"),
    F_R("fs_hz", "", "sample_rate_hz", 14000),
    F_I("bits", "", "bits_per_sample", 24),
    F_R("vFullScale", "", "voltage_fullscale_peak_V", 0),
    F_R("iFullScale", "", "current_fullscale_peak_A", 0),
    F_R("headroom", "", "fullscale_headroom", 1.2),
    F_R("jitter_ns", "", "timing_jitter_rms_ns", 0),
    F_R("clock_ppm", "", "clock_offset_ppm", 0),
    F_R("noise_lsb", "", "input_noise_lsb_rms", 0),
    F_GRP("grpRecord"),
    F_C("ctFormat", "", "format", "auto|ascii|binary|binary32|float32"),
};

//current transformer (tfsim <Devices><CurrentTransformer side=..>): use="false" is a linear (ideal) CT
static const Field g_ctFields[] = {
    F_GRP("grpCT"),
    F_RO("side", "", "side"),
    F_BC("ctModel", "", "use", "linear|hysteresis"),
    F_R("primary_A", "", "primary_A", 1200),
    F_R("secondary_A", "", "secondary_A", 5),
    F_R("winding_ohm", "", "winding_ohm", 0.3),
    F_R("burden_ohm", "", "burden_ohm", 1),
    F_GRP("grpCore"),
    F_R("core_area_m2", "", "core_area_m2", 1.5e-3),
    F_R("path_length_m", "", "path_length_m", 0.5),
    F_R("remanence_pu", "", "remanence_pu", 0),
    F_GRP("grpJA"),
    F_R("Ms_Apm", "", "Ms_Apm", 1.6e6),
    F_R("a_Apm", "", "a_Apm", 60),
    F_R("k_Apm", "", "k_Apm", 40),
    F_R("ja_c", "", "c", 0.2),
    F_R("ja_alpha", "", "alpha", 1e-4),
    F_R("step_us", "", "step_us", 10),
};

//voltage transformer (tfsim <Devices><VoltageTransformer side=..>): use="false" is an ideal VT, use="true" a CVT
//(capacitor divider, tuning reactor, saturable intermediate transformer: shows ferroresonance) with an
//optional ferroresonance suppression circuit
static const Field g_vtFields[] = {
    F_GRP("grpVT"),
    F_RO("side", "", "side"),
    F_BC("vtUse", "", "use", "ideal|modelled"),
    F_C("vtModel", "", "model", "cvt|inductive"),
    F_R("burden_VA", "", "burden_VA", 20),
    F_R("V_phase_rms", "", "V_phase_rms", 0),
    F_GRP("grpCVT"),
    F_R("C1_nF", "", "C1_nF", 4.4),
    F_R("C2_nF", "", "C2_nF", 40),
    F_R("Lc_H", "", "Lc_H", 0),
    F_R("Rc_ohm", "", "Rc_ohm", 600),
    F_GRP("grpVtCore"),
    F_R("L0_H", "", "L0_H", 2500),
    F_R("knee_pu", "", "knee_pu", 1.4),
    F_R("Ls_H", "", "Ls_H", 800),
    F_R("q_exp", "", "q", 9),
    F_GRP("grpFSC"),
    F_B("fsc_use", "", "fsc_use", 0),
    F_R("fsc_R_ohm", "", "fsc_R_ohm", 8000),
    F_R("fsc_knee_pu", "", "fsc_knee_pu", 1.4),
    F_R("fsc_Ls_H", "", "fsc_Ls_H", 100),
    F_GRP("grpIVT"),
    F_R("Rw_ohm", "", "Rw_ohm", 5000),
    F_R("Lw_H", "", "Lw_H", 50),
    F_R("Lm_H", "", "Lm_H", 4e5),
    F_R("Lsat_H", "", "Lsat_H", 400),
    F_R("Rfe_ohm", "", "Rfe_ohm", 8e8),
    F_R("Cs_nF", "", "Cs_nF", 0),
    F_R("Cg_nF", "", "Cg_nF", 0),
};


//generator controllers: one table per type (gencontrol.py DEF). tfsim rejects parameters the chosen type does not
//know, so each type has its own editor and a type change removes the other parameters.
static const Field g_exc_SEXS[] = {
    F_GRP("grpExciter"),
    F_B("ctlUse", "", "use", 1),
    F_C("ctlType", "", "type", "SEXS|IEEET1|AC1A|ST1A"),
    F_GRP("grpParams"),
    F_R("TA_TB", "", "TA_TB", 0.1),
    F_R("TB", "", "TB", 10.0),
    F_R("K", "", "K", 100.0),
    F_R("TE", "", "TE", 0.1),
    F_R("Emin", "", "Emin", 0.0),
    F_R("Emax", "", "Emax", 4.0),
    F_R("TR", "", "TR", 0.0),
};

static const Field g_exc_IEEET1[] = {
    F_GRP("grpExciter"),
    F_B("ctlUse", "", "use", 1),
    F_C("ctlType", "", "type", "SEXS|IEEET1|AC1A|ST1A"),
    F_GRP("grpParams"),
    F_R("TR", "", "TR", 0.02),
    F_R("KA", "", "KA", 200.0),
    F_R("TA", "", "TA", 0.02),
    F_R("VRmax", "", "VRmax", 6.0),
    F_R("VRmin", "", "VRmin", -6.0),
    F_R("KE", "", "KE", 1.0),
    F_R("TE", "", "TE", 0.5),
    F_R("KF", "", "KF", 0.05),
    F_R("TF", "", "TF", 1.0),
    F_R("E1", "", "E1", 3.0),
    F_R("SE1", "", "SE1", 0.3),
    F_R("E2", "", "E2", 2.25),
    F_R("SE2", "", "SE2", 0.1),
    F_S("sat", "", "sat"),
};

static const Field g_exc_AC1A[] = {
    F_GRP("grpExciter"),
    F_B("ctlUse", "", "use", 1),
    F_C("ctlType", "", "type", "SEXS|IEEET1|AC1A|ST1A"),
    F_GRP("grpParams"),
    F_R("TR", "", "TR", 0.0),
    F_R("TB", "", "TB", 0.0),
    F_R("TC", "", "TC", 0.0),
    F_R("KA", "", "KA", 400.0),
    F_R("TA", "", "TA", 0.02),
    F_R("VAmax", "", "VAmax", 14.5),
    F_R("VAmin", "", "VAmin", -14.5),
    F_R("TE", "", "TE", 0.8),
    F_R("KF", "", "KF", 0.03),
    F_R("TF", "", "TF", 1.0),
    F_R("KC", "", "KC", 0.2),
    F_R("KD", "", "KD", 0.38),
    F_R("KE", "", "KE", 1.0),
    F_R("E1", "", "E1", 4.18),
    F_R("SE1", "", "SE1", 0.1),
    F_R("E2", "", "E2", 3.14),
    F_R("SE2", "", "SE2", 0.03),
    F_R("VRmax", "", "VRmax", 6.03),
    F_R("VRmin", "", "VRmin", -5.43),
    F_S("sat", "", "sat"),
};

static const Field g_exc_ST1A[] = {
    F_GRP("grpExciter"),
    F_B("ctlUse", "", "use", 1),
    F_C("ctlType", "", "type", "SEXS|IEEET1|AC1A|ST1A"),
    F_GRP("grpParams"),
    F_R("TR", "", "TR", 0.02),
    F_R("TC", "", "TC", 1.0),
    F_R("TB", "", "TB", 10.0),
    F_R("TC1", "", "TC1", 0.0),
    F_R("TB1", "", "TB1", 0.0),
    F_R("KA", "", "KA", 200.0),
    F_R("TA", "", "TA", 0.02),
    F_R("VAmax", "", "VAmax", 7.0),
    F_R("VAmin", "", "VAmin", -6.4),
    F_R("VImax", "", "VImax", 0.5),
    F_R("VImin", "", "VImin", -0.5),
    F_R("VRmax", "", "VRmax", 7.0),
    F_R("VRmin", "", "VRmin", -6.4),
    F_R("KC", "", "KC", 0.08),
    F_R("KF", "", "KF", 0.0),
    F_R("TF", "", "TF", 1.0),
};
static const Field g_pss_PSS1A[] = {
    F_GRP("grpPSS"),
    F_B("ctlUse", "", "use", 1),
    F_C("ctlType", "", "type", "PSS1A|PSS2B"),
    F_GRP("grpParams"),
    F_R("Ks", "", "Ks", 20.0),
    F_R("Tw", "", "Tw", 10.0),
    F_R("T1", "", "T1", 0.15),
    F_R("T2", "", "T2", 0.03),
    F_R("T3", "", "T3", 0.0),
    F_R("T4", "", "T4", 0.0),
    F_R("Vsmax", "", "Vsmax", 0.1),
    F_R("Vsmin", "", "Vsmin", -0.1),
};

static const Field g_pss_PSS2B[] = {
    F_GRP("grpPSS"),
    F_B("ctlUse", "", "use", 1),
    F_C("ctlType", "", "type", "PSS1A|PSS2B"),
    F_GRP("grpParams"),
    F_R("Tw1", "", "Tw1", 2.0),
    F_R("Tw2", "", "Tw2", 2.0),
    F_R("T6", "", "T6", 0.0),
    F_R("Tw3", "", "Tw3", 2.0),
    F_R("Tw4", "", "Tw4", 0.0),
    F_R("T7", "", "T7", 2.0),
    F_R("Ks2", "", "Ks2", 0.0),
    F_R("Ks3", "", "Ks3", 1.0),
    F_R("T8", "", "T8", 0.5),
    F_R("T9", "", "T9", 0.1),
    F_R("M", "", "M", 5),
    F_R("N", "", "N", 1),
    F_R("Ks1", "", "Ks1", 20.0),
    F_R("T1", "", "T1", 0.15),
    F_R("T2", "", "T2", 0.03),
    F_R("T3", "", "T3", 0.15),
    F_R("T4", "", "T4", 0.03),
    F_R("T10", "", "T10", 0.0),
    F_R("T11", "", "T11", 0.0),
    F_R("Vsmax", "", "Vsmax", 0.1),
    F_R("Vsmin", "", "Vsmin", -0.1),
};
static const Field g_gov_TGOV1[] = {
    F_GRP("grpGovernor"),
    F_B("ctlUse", "", "use", 1),
    F_C("ctlType", "", "type", "TGOV1|IEEEG1|HYGOV|GAST"),
    F_GRP("grpParams"),
    F_R("R", "", "R", 0.05),
    F_R("T1", "", "T1", 0.5),
    F_R("Vmax", "", "Vmax", 1.0),
    F_R("Vmin", "", "Vmin", 0.0),
    F_R("T2", "", "T2", 3.0),
    F_R("T3", "", "T3", 10.0),
    F_R("Dt", "", "Dt", 0.0),
};

static const Field g_gov_IEEEG1[] = {
    F_GRP("grpGovernor"),
    F_B("ctlUse", "", "use", 1),
    F_C("ctlType", "", "type", "TGOV1|IEEEG1|HYGOV|GAST"),
    F_GRP("grpParams"),
    F_R("K", "", "K", 20.0),
    F_R("T1", "", "T1", 0.0),
    F_R("T2", "", "T2", 0.0),
    F_R("T3", "", "T3", 0.075),
    F_R("Uo", "", "Uo", 0.1),
    F_R("Uc", "", "Uc", -0.2),
    F_R("Pmax", "", "Pmax", 1.0),
    F_R("Pmin", "", "Pmin", 0.0),
    F_R("T4", "", "T4", 0.3),
    F_R("K1", "", "K1", 0.3),
    F_R("T5", "", "T5", 7.0),
    F_R("K3", "", "K3", 0.4),
    F_R("T6", "", "T6", 0.6),
    F_R("K5", "", "K5", 0.3),
    F_R("T7", "", "T7", 0.0),
    F_R("K7", "", "K7", 0.0),
};

static const Field g_gov_HYGOV[] = {
    F_GRP("grpGovernor"),
    F_B("ctlUse", "", "use", 1),
    F_C("ctlType", "", "type", "TGOV1|IEEEG1|HYGOV|GAST"),
    F_GRP("grpParams"),
    F_R("R", "", "R", 0.05),
    F_R("r", "", "r", 0.3),
    F_R("Tr", "", "Tr", 5.0),
    F_R("Tf", "", "Tf", 0.05),
    F_R("Tg", "", "Tg", 0.5),
    F_R("VELM", "", "VELM", 0.2),
    F_R("Gmax", "", "Gmax", 1.0),
    F_R("Gmin", "", "Gmin", 0.0),
    F_R("TW", "", "TW", 1.25),
    F_R("At", "", "At", 1.2),
    F_R("Dturb", "", "Dturb", 0.2),
    F_R("qNL", "", "qNL", 0.08),
};

static const Field g_gov_GAST[] = {
    F_GRP("grpGovernor"),
    F_B("ctlUse", "", "use", 1),
    F_C("ctlType", "", "type", "TGOV1|IEEEG1|HYGOV|GAST"),
    F_GRP("grpParams"),
    F_R("R", "", "R", 0.05),
    F_R("T1", "", "T1", 0.4),
    F_R("T2", "", "T2", 0.1),
    F_R("T3", "", "T3", 3.0),
    F_R("AT", "", "AT", 1.0),
    F_R("KT", "", "KT", 2.0),
    F_R("VMAX", "", "VMAX", 1.0),
    F_R("VMIN", "", "VMIN", 0.0),
    F_R("Dturb", "", "Dturb", 0.0),
};

struct CtlType { const char* type; const Field* fields; size_t n; };
#define CTL(t, a) {t, a, sizeof(a) / sizeof(Field)}
static const CtlType g_exciterTypes[] = {CTL("SEXS", g_exc_SEXS), CTL("IEEET1", g_exc_IEEET1), CTL("AC1A", g_exc_AC1A), CTL("ST1A", g_exc_ST1A)};
static const CtlType g_pssTypes[] = {CTL("PSS1A", g_pss_PSS1A), CTL("PSS2B", g_pss_PSS2B)};
static const CtlType g_governorTypes[] = {CTL("TGOV1", g_gov_TGOV1), CTL("IEEEG1", g_gov_IEEEG1), CTL("HYGOV", g_gov_HYGOV), CTL("GAST", g_gov_GAST)};
#undef CTL

template <size_t N>
constexpr size_t countOf(const Field (&)[N]) { return N; }
