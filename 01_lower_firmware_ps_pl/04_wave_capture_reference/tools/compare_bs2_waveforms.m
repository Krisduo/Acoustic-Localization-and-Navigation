% 比较无遮挡和遮挡基站2：直接运行，自动读取两个CSV并保存图和报告。
% 按文件原始基站标记筛选，不修改标记，不归一化、不对齐、不补帧。
toolFolder = fileparts(mfilename('fullpath'));
addpath(toolFolder);
dataFolder = fullfile(toolFolder, '..', 'data');
openWave = view_waveform_csv(fullfile(dataFolder,'无遮挡','波形数据.csv'),[],false);
blockedWave = view_waveform_csv(fullfile(dataFolder,'遮挡基站2','波形数据.csv'),[],false);
assert(openWave.sample_rate_hz == blockedWave.sample_rate_hz && ...
    openWave.sample_count == blockedWave.sample_count, 'Sampling settings differ');
directWindowMs = [22,26]; % 包含基站2约24 ms的第一组声脉冲
lateWindowMs = [26,60];
openStats = stationStats(openWave,2,directWindowMs,lateWindowMs);
blockedStats = stationStats(blockedWave,2,directWindowMs,lateWindowMs);
peakRatio = median(blockedStats.directPeak)/median(openStats.directPeak);
rmsRatio = median(blockedStats.directRms)/median(openStats.directRms);
energyRatio = median(blockedStats.directEnergy)/median(openStats.directEnergy);
detectorShiftMs = median(blockedStats.detectedMs,'omitnan') - ...
                  median(openStats.detectedMs,'omitnan');
% 基站4第一组声脉冲作为参考；不把不同基站的幅值相互比较。
openBs4 = stationStats(openWave,4,[14,18],lateWindowMs);
blockedBs4 = stationStats(blockedWave,4,[14,18],lateWindowMs);
bs4RmsRatio = median(blockedBs4.directRms)/median(openBs4.directRms);

% 代表帧选为22--26 ms RMS最接近本组中位数的帧。
[~,openRow] = min(abs(openStats.directRms-median(openStats.directRms)));
[~,blockedRow] = min(abs(blockedStats.directRms-median(blockedStats.directRms)));
t = openWave.time_ms(:).';
blue = [0.12,0.38,0.75]; orange = [0.85,0.30,0.10];
fig = figure('Name','BS2 obstruction comparison','Color','w','Position',[70 70 1500 900]);
tiledlayout(2,2,'TileSpacing','compact');
nexttile;
plot(t,openStats.pcm(openRow,:),'Color',blue); hold on;
plot(t,blockedStats.pcm(blockedRow,:),'Color',orange);
xlim([0,60]); ylim([-9000,9000]); grid on;
xlabel('Time from capture start (ms)'); ylabel('PCM24 (original scale)');
title('Representative frames | same vertical scale');
legend(sprintf('Unobstructed: original frame %d',openStats.sequence(openRow)), ...
       sprintf('Blocked BS2: original frame %d',blockedStats.sequence(blockedRow)), ...
       'Location','northeast');
nexttile;
plot(t,openStats.pcm(openRow,:),'Color',blue); hold on;
plot(t,blockedStats.pcm(blockedRow,:),'Color',orange);
xlim(directWindowMs); ylim([-9000,9000]); grid on;
xlabel('Time from capture start (ms)'); ylabel('PCM24 (original scale)');
title(sprintf('First pulse | median peak %.0f -> %.0f (%.1f%% lower)', ...
    median(openStats.directPeak),median(blockedStats.directPeak),100*(1-peakRatio)));
nexttile;
% 31点约0.20 ms的滑动RMS，先对每帧求包络，再对所有帧取中位数。
% 不直接平均原始波形，避免不同帧的相位差使幅值相互抵消。
plot(t,median(openStats.envelope,1),'Color',blue,'LineWidth',1.5); hold on;
plot(t,median(blockedStats.envelope,1),'Color',orange,'LineWidth',1.5);
xlim([20,60]); grid on;
xlabel('Time from capture start (ms)'); ylabel('Median local RMS (PCM24)');
title('All frames: median 31-sample RMS envelope');
legend(sprintf('Unobstructed (%d frames)',numel(openStats.sequence)), ...
       sprintf('Blocked BS2 (%d frames)',numel(blockedStats.sequence)));
nexttile;
scatter(openStats.sequence,openStats.directRms,24,blue,'filled'); hold on;
scatter(blockedStats.sequence,blockedStats.directRms,24,orange,'filled');
yline(median(openStats.directRms),'--','Color',blue);
yline(median(blockedStats.directRms),'--','Color',orange);
grid on; ylim([0,2800]); xlim([0,240]);
xlabel('Original frame sequence (separate captures)'); ylabel('22--26 ms RMS (PCM24)');
title(sprintf('Every BS2-labelled frame | median RMS %.0f -> %.0f', ...
    median(openStats.directRms),median(blockedStats.directRms)));
sgtitle('BS2-labelled waveforms: attenuation remains visible with identical axes');
for ax = findall(fig,'Type','axes').'
    ax.Toolbar.Visible = 'off';
end
resultFolder = fullfile(dataFolder,'基站2遮挡对比');
if ~isfolder(resultFolder), mkdir(resultFolder); end
exportgraphics(fig,fullfile(resultFolder,'基站2遮挡对比.png'),'Resolution',150);

fid = fopen(fullfile(resultFolder,'基站2遮挡对比结果.txt'),'wt','n','UTF-8');
if fid<0, error('Cannot write comparison report'); end
cleanupReport = onCleanup(@() fclose(fid));
fprintf(fid,'基站2波形对比：无遮挡 vs 遮挡基站2\n');
fprintf(fid,'现场信息：两组采集点均为(-8.11,5.04)，节点高度0.237 m；遮挡物放在基站2发射器前。材质、尺寸、覆盖情况尚未知。\n');
fprintf(fid,'分析使用所有标记0x0002的完整帧，数量分别为%d和%d；未归一化、未对齐、未按幅值剔除帧。\n', ...
    numel(openStats.sequence),numel(blockedStats.sequence));
fprintf(fid,'22--26 ms窗口包含首组脉冲，可能同时含短延迟反射，不等同于分离出的纯直达声。\n');
fprintf(fid,'指标（各帧指标取中位数）, 无遮挡, 遮挡基站2\n');
fprintf(fid,'22--26 ms绝对峰值(PCM24), %.1f, %.1f\n',median(openStats.directPeak),median(blockedStats.directPeak));
fprintf(fid,'22--26 ms RMS(PCM24), %.4f, %.4f\n',median(openStats.directRms),median(blockedStats.directRms));
fprintf(fid,'原节点阈值算法首峰时间(ms，未加固定补偿), %.4f, %.4f\n', ...
    median(openStats.detectedMs,'omitnan'),median(blockedStats.detectedMs,'omitnan'));
fprintf(fid,'全帧最大绝对峰时间(ms), %.4f, %.4f\n',median(openStats.globalPeakMs),median(blockedStats.globalPeakMs));
fprintf(fid,'26--60 ms RMS(PCM24), %.4f, %.4f\n',median(openStats.lateRms),median(blockedStats.lateRms));
fprintf(fid,'绝对峰值下降%.2f%%，RMS下降%.2f%%，窗口平方和下降%.2f%%（相同采样率与时窗，未换算声压或焦耳）。\n', ...
    100*(1-peakRatio),100*(1-rmsRatio),100*(1-energyRatio));
fprintf(fid,'原阈值检测首峰中位数延后%.4f ms；信号衰减也会使固定阈值触发变晚，不能直接解释为声传播路径延长。\n',detectorShiftMs);
fprintf(fid,'基站4参考：14--18 ms窗口RMS中位数%.4f -> %.4f，变化%+.2f%%。\n', ...
    median(openBs4.directRms),median(blockedBs4.directRms),100*(bs4RmsRatio-1));
fprintf(fid,'图中代表帧分别为原始序号%d、%d（按首脉冲窗口RMS最接近各自中位数选择）；统计包含全部帧。\n', ...
    openStats.sequence(openRow),blockedStats.sequence(blockedRow));
fprintf(fid,'两组的帧序号来自不同采集，不能逐行视为同一时刻配对。自动纵轴或归一化容易掩盖幅值下降。\n');
fprintf(fid,'标签限制：遮挡基站2文件仅含基站1/2/4标记，且各标记帧数不均；本分析保留原始标签，未独立验证每帧的物理发射基站。\n');
fprintf(fid,'首组脉冲仍存在。遮挡不完全、绕射、反射或结构传声均可能产生残余信号；仅凭现有波形不能确定具体原因。\n');
clear cleanupReport;
fprintf('BS2 counts: %d / %d\n',numel(openStats.sequence),numel(blockedStats.sequence));
fprintf('Peak median %.1f -> %.1f, RMS %.4f -> %.4f, energy ratio %.6f\n', ...
    median(openStats.directPeak),median(blockedStats.directPeak), ...
    median(openStats.directRms),median(blockedStats.directRms),energyRatio);
fprintf('Detector shift %.4f ms; BS4 RMS ratio %.6f\n',detectorShiftMs,bs4RmsRatio);

function s = stationStats(wave,station,directWindow,lateWindow)
mask = wave.base_station == sprintf('0x%04X',station);
assert(any(mask),'Requested station absent');
s.sequence = wave.sequence(mask);
s.pcm = double(wave.pcm24(mask,:));
t = wave.time_ms(:).'; fs = wave.sample_rate_hz;
direct = t>=directWindow(1) & t<directWindow(2);
late = t>=lateWindow(1) & t<lateWindow(2);
s.directPeak = max(abs(s.pcm(:,direct)),[],2);
s.directEnergy = sum(s.pcm(:,direct).^2,2);
s.directRms = sqrt(mean(s.pcm(:,direct).^2,2));
s.lateRms = sqrt(mean(s.pcm(:,late).^2,2));
s.envelope = sqrt(movmean(s.pcm.^2,31,2));
[~,idx] = max(abs(s.pcm),[],2);
s.globalPeakMs = (idx-1)*1000/fs;
sampleIndex = 0:wave.sample_count-1;
decay = 0.995.^sampleIndex;
threshold = 500*ones(size(sampleIndex));
threshold((sampleIndex+2)/fs<0.06)=1000;
threshold((sampleIndex+2)/fs<0.03)=2000;
threshold((sampleIndex+2)/fs<0.02)=4000;
threshold((sampleIndex+2)/fs<0.01)=8000;
s.detectedMs = nan(size(s.sequence));
for row=1:size(s.pcm,1)
    envelope = decay.*cummax(abs(s.pcm(row,:))./decay);
    candidates = find(envelope(1:end-2)>envelope(2:end-1) & ...
        envelope(2:end-1)>envelope(3:end) & ...
        envelope(1:end-2)>threshold(1:end-2))-1;
    candidates = candidates(candidates>=round(0.001*fs) & candidates<=wave.sample_count-4);
    if ~isempty(candidates), s.detectedMs(row)=candidates(1)*1000/fs; end
end
end
