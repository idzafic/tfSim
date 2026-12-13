model SMIB
  inner OpenIPSL.Electrical.SystemBase SysData(S_b = 100000000.0, fn = 50);
  OpenIPSL.Electrical.Buses.Bus B1(V_b = 6e3, v_0 = 1.0000000000000004, angle_0 = 0.2243329146417938);
  OpenIPSL.Electrical.Buses.Bus B2(V_b = 220e3, v_0 = 1.0082980002965238, angle_0 = 0.15286266104805693);
  OpenIPSL.Electrical.Buses.Bus B3(V_b = 220e3, v_0 = 1.0000221523857415, angle_0 = 0.0120673821256048);
  OpenIPSL.Electrical.Machines.PSSE.GENROU gen(V_b = 6e3, M_b = 200000000.0, P_0 = 120000000.0,
    Q_0 = -9581163.35943469, v_0 = 1.0000000000000004, angle_0 = 0.2243329146417938, Tpd0 = 8.0, Tppd0 = 0.03,
    Tpq0 = 0.4, Tppq0 = 0.05, H = 4.0, D = 0.0, Xd = 1.8, Xq = 1.7,
    Xpd = 0.4, Xpq = 0.6, Xppd = 0.30000000000000004, Xppq = 0.30000000000000004, Xl = 0.15, S10 = 0.1, S12 = 0.4,
    R_a = 0.02);
  OpenIPSL.Electrical.Controls.PSSE.ES.SEXS exc(T_AT_B = 0.1, T_B = 10.0, K = 100.0, T_E = 0.1,
    E_MIN = -10.0, E_MAX = 10.0);
  OpenIPSL.Electrical.Controls.PSSE.TG.TGOV1 gov(R = 0.05, D_t = 0.0, T_1 = 0.5, T_2 = 3.0,
    T_3 = 10.0, V_MAX = 1.0, V_MIN = 0.0);
  OpenIPSL.Electrical.Branches.PwLine tr(R = 2.066115702479339e-05, X = 0.06, G = 0, B = 0);
  OpenIPSL.Electrical.Branches.PwLine ln(R = 0.014222103035442205, X = 0.11854948483344818, G = 0.0049646867754198735, B = 0.1907837055338064);
  OpenIPSL.Electrical.Branches.PwLine src(R = 0.0010537190082644627, X = 0.010330578512396695, G = 0, B = 0);
  OpenIPSL.Electrical.Buses.InfiniteBus inf(V_b = 220e3, v_0 = 0.9984954950694304, angle_0 = 0);
  Modelica.Blocks.Sources.Step vstep(height = 0.05, startTime = 1.0);
  Modelica.Blocks.Sources.Constant zero(k = 0);
equation
  connect(gen.p, B1.p); connect(B1.p, tr.p); connect(tr.n, B2.p); connect(B2.p, ln.p); connect(ln.n, B3.p);
  connect(B3.p, src.p); connect(src.n, inf.p);
  connect(exc.EFD, gen.EFD); connect(gen.EFD0, exc.EFD0); connect(gen.ETERM, exc.ECOMP); connect(gen.XADIFD, exc.XADIFD);
  connect(vstep.y, exc.VOTHSG); connect(zero.y, exc.VOEL); connect(zero.y, exc.VUEL);
  connect(gov.PMECH, gen.PMECH); connect(gen.SPEED, gov.SPEED); connect(gen.PMECH0, gov.PMECH0);
end SMIB;
