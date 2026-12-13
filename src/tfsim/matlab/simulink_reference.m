function simulink_reference(request_json)
% SIMULINK_REFERENCE  Bergeron (Distributed Parameters Line) reference for the tfsim comparison.
%
% STATUS: NOT EXECUTED. This file was rewritten from the earlier template without access to MATLAB,
% so block names and mask parameters below are unverified. The first run on a licensed installation
% must check them against the documentation of that release. Do not quote any result of this
% file until matlab_meta*.json files exist from an actual run.
%
% Input: JSON written by tfsim.experiment (see run_matlab). Output per scenario and step:
%   <scenario>_<step>us.csv   header: t,VLa,VLb,VLc,ILa,ILb,ILc,VRa,VRb,VRc,IRa,IRb,IRc
%                             t = 0 at the fault inception, SI units, currents INTO the line at both ends.
%   <scenario>_<step>us.json  matlab_release, toolboxes, block paths, solver settings, Ts, inception time,
%                             wall clock time of the run, Simulink restrictions applied.
% Restriction: the Distributed Parameters Line block takes positive and zero sequence data. Fully
% unsymmetrical 3x3 lines are therefore SKIPPED here (reported in the JSON), not approximated.
req = jsondecode(fileread(request_json));
P = jsondecode(fileread(fullfile(req.out_dir, 'params.json')));
ver_info = ver; rel = version('-release');
if ~P.transposed
    warning('Unsymmetrical line: not supported by the sequence data block. Nothing written.');
    return;
end
for s = 1:numel(req.scenarios)
  sc = req.scenarios(s);
  for st = req.steps_us(:)'
    Ts = st*1e-6;
    mdl = 'tfsim_fault_ref';
    if bdIsLoaded(mdl), close_system(mdl, 0); end
    new_system(mdl); open_system(mdl);
    add_block('powerlib/powergui', [mdl '/powergui'], 'SimulationMode', 'Discrete', 'SampleTime', num2str(Ts));
    % Sources: ideal three phase source (peak phase EMF) followed by the Z1/Z0 series impedance block.
    for side = ["L" "R"]
      E = P.("E_" + side);                          % peak phase EMF, complex as [re im] per phase
      Vll_rms = abs(complex(E(1,1), E(1,2))) * sqrt(3) / sqrt(2);
      ang = rad2deg(angle(complex(E(1,1), E(1,2))));
      src = sprintf('%s/Src%s', mdl, side);
      add_block('powerlib/Electrical Sources/Three-Phase Source', src, 'Voltage', num2str(Vll_rms), ...
        'PhaseAngle', num2str(ang), 'Frequency', num2str(P.freq), 'NonIdealSource', 'off');
      z = sprintf('%s/Z%s', mdl, side);
      add_block('powerlib/Elements/Three-Phase Mutual Inductance Z1-Z0', z, ...
        'PositiveSequence', mat2str([P.("gen" + side).R1 P.("gen" + side).L1]), ...
        'ZeroSequence', mat2str([P.("gen" + side).R0 P.("gen" + side).L0]));
    end
    % Line sections with the fault block between them.
    len = [sc.x_km, P.length_km - sc.x_km];
    for k = 1:2
      blk = sprintf('%s/Line%d', mdl, k);
      add_block('powerlib/Elements/Distributed Parameters Line', blk, 'Frequency', num2str(P.freq), ...
        'Resistances', mat2str([P.seq1.R P.seq0.R]), 'Inductances', mat2str([P.seq1.L P.seq0.L]), ...
        'Capacitances', mat2str([P.seq1.C P.seq0.C]), 'Length', num2str(len(k)));
    end
    flt = [mdl '/Fault'];
    ft = sc.type;
    add_block('powerlib/Elements/Three-Phase Fault', flt, 'FaultA', onoff(contains(ft,'A') || strcmp(ft,'ABC')), ...
      'FaultB', onoff(contains(ft,'B')), 'FaultC', onoff(contains(ft,'C')), ...
      'GroundFault', onoff(contains(ft,'G')), 'FaultResistance', num2str(sc.rf), 'GroundResistance', num2str(sc.rf), ...
      'SwitchTimes', mat2str([req.t_prefault_ms*1e-3 1e9]), 'External', 'off', 'InitialStates', '0');
    % WIRING: connect Src -> Z -> V-I measurement -> Line1 -> Fault -> Line2 -> measurement -> Z -> Src.
    % Port wiring depends on the release and is intentionally left to the first verified run:
    error('tfsim:simulink_reference:unverified', ...
      ['Wiring and logging of the model are not implemented in this unverified template. ' ...
       'Complete and verify on a licensed MATLAB before use.']);
  end
end
end
function s = onoff(b), if b, s = 'on'; else, s = 'off'; end, end
