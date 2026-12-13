model E1
  parameter Integer n = 200;
  parameter Real dx = 0.5, L = 0.00092, C = 1.25e-08, R = 0.0;
  parameter Real wn[n + 1] = cat(1, {dx / 2}, fill(dx, n - 1), {dx / 2});
  Real v[n + 1](start = {exp(-((k - 1) * dx - 50.0) ^ 2 / (2 * 2.0 ^ 2)) for k in 1:n + 1}, each fixed = true);
  Real i[n](each start = 0, each fixed = true);
  Real energy;
equation
  wn[1] * C * der(v[1]) = -i[1];
  for k in 2:n loop
    wn[k] * C * der(v[k]) = i[k - 1] - i[k];
  end for;
  wn[n + 1] * C * der(v[n + 1]) = i[n];
  for k in 1:n loop
    L * der(i[k]) = (v[k] - v[k + 1]) / dx - R * i[k];
  end for;
  energy = 0.5 * C * sum(wn[k] * v[k] ^ 2 for k in 1:n + 1) + 0.5 * L * dx * sum(i[k] ^ 2 for k in 1:n);
end E1;
