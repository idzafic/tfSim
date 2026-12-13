model E2
  constant Real pi = 3.14159265358979323846;
  parameter Integer n = 200;
  parameter Real dx = 0.5, L = 0.00092, C = 1.25e-08, R = 0.035;
  parameter Real wn[n + 1] = cat(1, {dx / 2}, fill(dx, n - 1), {dx / 2});
  parameter Real Rs = 2.0, Ls = 0.08, Cs = 1e-9, Ron = 0.01, Rload = 400.0, Rf = 0.1, tf = 0.010;
  Real v[n + 1](each start = 0, each fixed = true);
  Real i[n](each start = 0, each fixed = true);
  Real isrc(start = 0, fixed = true), vsw(start = 0, fixed = true);
  Real ifault, iterm;
equation
  Ls * der(isrc) = 179600.0 * sin(2 * pi * 50 * time) - Rs * isrc - vsw;
  Cs * der(vsw) = isrc - (vsw - v[1]) / Ron;
  iterm = (vsw - v[1]) / Ron;
  ifault = if time >= tf then v[77] / Rf else 0;
  wn[1] * C * der(v[1]) = iterm - i[1];
  for k in 2:n loop
    wn[k] * C * der(v[k]) = i[k - 1] - i[k] - (if k == 77 then ifault else 0);
  end for;
  wn[n + 1] * C * der(v[n + 1]) = i[n] - v[n + 1] / Rload;
  for k in 1:n loop
    L * der(i[k]) = (v[k] - v[k + 1]) / dx - R * i[k];
  end for;
end E2;
