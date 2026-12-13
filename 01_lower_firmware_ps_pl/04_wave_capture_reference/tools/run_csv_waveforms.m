% 打开此脚本，点击“运行”或按 F5。
% 三个可选实验：'无遮挡'、'遮挡基站1'、'遮挡基站2'。
experiment = '遮挡基站1';

% [] 表示显示所有完整帧；也可以填写原始帧序号，例如 [0 4 8]。
% 原始帧序号从 0 开始，并非 CSV 的行号。
frameSequences = [];

toolFolder = fileparts(mfilename('fullpath'));
addpath(toolFolder);
csvPath = fullfile(toolFolder, '..', 'data', experiment, '波形数据.csv');

% 按基站打开窗口，每页 12 张独立曲线，按钮切换页码。
% waveData.pcm24 每行一帧；sequence、base_station、acoustic_slot 对应该行。
waveData = view_waveform_csv(csvPath, frameSequences, true);
