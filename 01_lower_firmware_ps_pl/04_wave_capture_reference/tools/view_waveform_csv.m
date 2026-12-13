function result = view_waveform_csv(csvPath, frameSequences, showPlot)
%VIEW_WAVEFORM_CSV Read and plot the organized frame-by-sample waveform CSV.
%   result = view_waveform_csv('波形数据.csv');
%   result = view_waveform_csv('波形数据.csv', [0 4 8]);
%   result = view_waveform_csv('波形数据.csv', [], false); % read without figures
% Original frame sequences are zero based; missing frames are not filled.
% PCM24 is kept exactly as signed integer-valued single precision samples.

if nargin < 2
    frameSequences = [];
end
if nargin < 3
    showPlot = true;
end
if ~isempty(frameSequences)
    validateattributes(frameSequences, {'numeric'}, ...
        {'vector', 'finite', 'integer', 'nonnegative'});
end

fid = fopen(csvPath, 'rt', 'n', 'UTF-8');
if fid < 0
    error('view_waveform_csv:OpenFailed', 'Cannot open CSV: %s', csvPath);
end
cleanup = onCleanup(@() fclose(fid));
headerLine = fgetl(fid);
if ~ischar(headerLine)
    error('view_waveform_csv:EmptyFile', 'The CSV is empty');
end
headerLine = erase(headerLine, char(65279)); % UTF-8 BOM if returned by fgetl
headers = strsplit(headerLine, ',');
required = {'frame_seq','base_station','acoustic_slot','sample_rate_hz','sample_count'};
if numel(headers) <= 5 || ~isequal(headers(1:5), required)
    error('view_waveform_csv:Format', 'Unexpected waveform CSV header');
end
samples = numel(headers) - 5;
if ~strcmp(headers{6}, 'pcm24_00000') || ...
        ~strcmp(headers{end}, sprintf('pcm24_%05d', samples - 1))
    error('view_waveform_csv:Format', 'Unexpected PCM column indices');
end

% Read the hex station address as text, and all other columns as numbers.
% Avoid readtable generating more than 15000 separate table variables.
format = ['%f%s', repmat('%f', 1, numel(headers) - 2)];
columns = textscan(fid, format, 'Delimiter', ',', ...
    'CollectOutput', true, 'ReturnOnError', false);
if numel(columns) ~= 3 || isempty(columns{1})
    error('view_waveform_csv:NoFrames', 'No waveform rows found');
end
sequences = columns{1};
bases = string(columns{2});
numbers = columns{3};
if size(numbers, 1) ~= numel(sequences) || ...
        size(numbers, 2) ~= samples + 3 || numel(bases) ~= numel(sequences)
    error('view_waveform_csv:Format', 'Inconsistent waveform row dimensions');
end
slots = numbers(:, 1);
rates = numbers(:, 2);
counts = numbers(:, 3);
pcm = numbers(:, 4:end);
if any(~isfinite(numbers(:))) || any(~isfinite(sequences)) || ...
        any(sequences < 0 | sequences ~= fix(sequences)) || ...
        numel(unique(sequences)) ~= numel(sequences) || ...
        any(counts ~= samples) || any(rates <= 0 | rates ~= rates(1)) || ...
        any(slots < 0 | slots >= 4 | slots ~= fix(slots)) || ...
        any(pcm(:) < -8388608 | pcm(:) > 8388607 | pcm(:) ~= fix(pcm(:))) || ...
        any(cellfun(@isempty, regexp(cellstr(bases), '^0x[0-9A-Fa-f]{4}$', 'once')))
    error('view_waveform_csv:Values', 'Invalid waveform metadata or PCM24 samples');
end

availableSequences = sequences;
if ~isempty(frameSequences)
    missing = frameSequences(~ismember(frameSequences, sequences));
    if ~isempty(missing)
        error('view_waveform_csv:MissingFrames', ...
              'These original frame sequences are absent: %s', mat2str(missing));
    end
    keep = ismember(sequences, frameSequences);
else
    keep = true(size(sequences));
end
[experimentFolder, ~, ~] = fileparts(csvPath);
[~, condition] = fileparts(experimentFolder);
result = struct('condition', condition, 'source_file', csvPath, ...
    'sequence', sequences(keep), 'base_station', bases(keep), ...
    'acoustic_slot', slots(keep), 'sample_rate_hz', rates(1), ...
    'sample_count', samples, 'time_ms', (0:samples-1).' * 1000 / rates(1), ...
    'pcm24', single(pcm(keep, :)), 'available_sequences', availableSequences);
fprintf('%s: %d frames, %d samples/frame, %.0f Hz.\n', ...
        condition, numel(result.sequence), samples, result.sample_rate_hz);

if showPlot
    stations = unique(result.base_station, 'stable');
    for k = 1:numel(stations)
        frameRows = find(result.base_station == stations(k));
        openStationWindow(result, stations(k), frameRows);
    end
end
end


function openStationWindow(data, station, frameRows)
framesPerPage = 12;
pageCount = ceil(numel(frameRows) / framesPerPage);
page = 1;
fig = figure('Name', sprintf('%s | BS %s', data.condition, station), ...
             'NumberTitle', 'off', 'Color', 'w', 'Position', [80 80 1500 900]);
axesHandles = gobjects(framesPerPage, 1);
for j = 1:framesPerPage
    axesHandles(j) = subplot(4, 3, j, 'Parent', fig);
    pos = axesHandles(j).Position;
    axesHandles(j).Position = [pos(1), 0.08 + 0.91*pos(2), pos(3), 0.91*pos(4)];
end
previous = uicontrol(fig, 'Style', 'pushbutton', 'String', '上一页', ...
    'Units', 'normalized', 'Position', [0.29 0.02 0.1 0.04], ...
    'Tag', 'wave_previous', 'Callback', @(~,~) changePage(-1));
status = uicontrol(fig, 'Style', 'text', 'Units', 'normalized', ...
    'Position', [0.40 0.02 0.2 0.04], 'BackgroundColor', 'w', 'FontSize', 11);
next = uicontrol(fig, 'Style', 'pushbutton', 'String', '下一页', ...
    'Units', 'normalized', 'Position', [0.61 0.02 0.1 0.04], ...
    'Tag', 'wave_next', 'Callback', @(~,~) changePage(1));
drawPage();

    function changePage(delta)
        page = min(pageCount, max(1, page + delta));
        drawPage();
    end

    function drawPage()
        first = (page - 1)*framesPerPage + 1;
        last = min(page*framesPerPage, numel(frameRows));
        currentRows = frameRows(first:last);
        for j = 1:framesPerPage
            ax = axesHandles(j);
            cla(ax);
            title(ax, '');
            xlabel(ax, '');
            ylabel(ax, '');
            if j > numel(currentRows)
                ax.Visible = 'off';
                continue;
            end
            row = currentRows(j);
            plot(ax, data.time_ms, double(data.pcm24(row, :)), 'b-');
            ax.Visible = 'on';
            grid(ax, 'on');
            xlim(ax, [data.time_ms(1), data.time_ms(end)]);
            xlabel(ax, 'Time (ms)');
            ylabel(ax, 'PCM24');
            title(ax, sprintf('Frame %d | slot %d', ...
                  data.sequence(row), data.acoustic_slot(row)));
        end
        sgtitle(fig, sprintf('%s | BS %s | %d frames', ...
                data.condition, station, numel(frameRows)), 'Interpreter', 'none');
        status.String = sprintf('Page %d / %d', page, pageCount);
        previous.Enable = onOff(page > 1);
        next.Enable = onOff(page < pageCount);
        fig.UserData = struct('page', page, 'page_count', pageCount, ...
            'base_station', station, 'visible_sequences', data.sequence(currentRows));
    end
end


function value = onOff(enabled)
if enabled
    value = 'on';
else
    value = 'off';
end
end
