% 无遮挡波形定位核对：打开后运行。目标坐标仅用于比较，不参与解算。
targetXY = [-8.11, 5.04];
tagHeight = 0.237;
anchorXYZ = [-9.92, 6.72, 1.098; 0, 6.72, 1.087; ...
              0, 0, 1.126; -9.92, 0, 1.112];
soundSpeeds = [340, 345]; % 340 为节点启动默认值；345 仅用于声速敏感性比较
fixedCorrectionMs = 0.65; % 原 distance_calculator.c：50/fs + 330 us

toolFolder = fileparts(mfilename('fullpath'));
addpath(toolFolder);
dataFolder = fullfile(toolFolder, '..', 'data');
wave = view_waveform_csv(fullfile(dataFolder, '无遮挡', '波形数据.csv'), [], false);
fs = wave.sample_rate_hz;
fixedCorrectionMs = (50 / fs + 330e-6) * 1000;
sampleIndex = 0:wave.sample_count-1;
decay = 0.995 .^ sampleIndex;
threshold = 500 * ones(size(sampleIndex));
threshold((sampleIndex+2)/fs < 0.06) = 1000;
threshold((sampleIndex+2)/fs < 0.03) = 2000;
threshold((sampleIndex+2)/fs < 0.02) = 4000;
threshold((sampleIndex+2)/fs < 0.01) = 8000;
rawPeakMs = nan(numel(wave.sequence),1);
globalPeakMs = rawPeakMs;
for row = 1:size(wave.pcm24,1)
    magnitude = abs(double(wave.pcm24(row,:)));
    envelope = decay .* cummax(magnitude ./ decay);
    candidates = find(envelope(1:end-2) > envelope(2:end-1) & ...
        envelope(2:end-1) > envelope(3:end) & ...
        envelope(1:end-2) > threshold(1:end-2)) - 1;
    candidates = candidates(candidates >= round(0.001*fs) & ...
                            candidates <= wave.sample_count-4);
    if ~isempty(candidates)
        rawPeakMs(row) = candidates(1)*1000/fs;
    end
    [~, peak] = max(magnitude);
    globalPeakMs(row) = (peak-1)*1000/fs;
end
tofMs = rawPeakMs + fixedCorrectionMs;
medianTofMs = nan(4,1);
medianGlobalMs = nan(4,1);
frameCounts = zeros(4,1);
for bs = 1:4
    mask = wave.base_station == sprintf('0x%04X', bs);
    frameCounts(bs) = sum(mask);
    medianTofMs(bs) = median(tofMs(mask), 'omitnan');
    medianGlobalMs(bs) = median(globalPeakMs(mask), 'omitnan');
end
if any(~isfinite(medianTofMs))
    error('check_wave_position:MissingStation', 'Four station TOFs are required');
end

targetDistances = sqrt(sum((anchorXYZ - [targetXY, tagHeight]).^2,2));
estimatedXY = zeros(numel(soundSpeeds),2);
positionErrors = zeros(numel(soundSpeeds),1);
rangeRms = zeros(numel(soundSpeeds),1);
for k = 1:numel(soundSpeeds)
    measuredDistances = medianTofMs * soundSpeeds(k) / 1000;
    % Start at the anchor centroid; the target location is not an initial guess.
    estimatedXY(k,:) = solveXY(anchorXYZ, tagHeight, measuredDistances);
    positionErrors(k) = norm(estimatedXY(k,:) - targetXY);
    residual = sqrt(sum((anchorXYZ - [estimatedXY(k,:),tagHeight]).^2,2)) ...
               - measuredDistances;
    rangeRms(k) = sqrt(mean(residual.^2));
end
fprintf('TOF medians (BS1..4), ms: %s\n', mat2str(medianTofMs.',6));
for k=1:numel(soundSpeeds)
    fprintf('c=%.0f m/s: (%.4f, %.4f), target offset %.4f m, range RMS %.4f m\n', ...
        soundSpeeds(k), estimatedXY(k,1),estimatedXY(k,2),positionErrors(k),rangeRms(k));
end

resultFolder = fullfile(dataFolder, '定位核对');
if ~isfolder(resultFolder), mkdir(resultFolder); end
fig = figure('Name','Unobstructed waveform position check','Color','w', ...
             'Position',[80 80 1500 900]);
tiledlayout(2,3,'TileSpacing','compact');
waveTiles = [1, 2, 4, 5];
for bs = 1:4
    row = find(wave.base_station == sprintf('0x%04X',bs),1);
    nexttile(waveTiles(bs));
    plot(wave.time_ms, double(wave.pcm24(row,:)),'Color',[0.15 0.35 0.65]);
    xline(rawPeakMs(row),'--','First detected peak','Color',[0.78 0.2 0.1]);
    grid on; xlim([0,60]); xlabel('Time from capture start (ms)'); ylabel('PCM24');
    title(sprintf('BS%d | original frame %d',bs,wave.sequence(row)));
end
nexttile(3);
plot([anchorXYZ(:,1);anchorXYZ(1,1)],[anchorXYZ(:,2);anchorXYZ(1,2)], ...
    ':','Color',[0.65 0.65 0.65]); hold on;
scatter(anchorXYZ(:,1),anchorXYZ(:,2),55,'k','filled');
for bs=1:4
    text(anchorXYZ(bs,1)+0.15,anchorXYZ(bs,2)+0.12,sprintf('BS%d',bs));
end
scatter(targetXY(1),targetXY(2),75,'r','x','LineWidth',2);
scatter(estimatedXY(:,1),estimatedXY(:,2),55,[0.2 0.5 0.7;0.3 0.6 0.3],'filled');
text(-8.8,3.5,sprintf('Target: (%.2f, %.2f)\nc=340: (%.3f, %.3f)\nc=345: (%.3f, %.3f)', ...
    targetXY,estimatedXY(1,:),estimatedXY(2,:)),'FontSize',10);
axis equal; grid on; xlim([-10.7,0.7]); ylim([-0.6,7.4]);
xlabel('X (m)'); ylabel('Y (m)'); title('Position from four TOF medians');
nexttile(6);
plot(1:4,targetDistances,'ko-','LineWidth',1.2);hold on;
plot(1:4,medianTofMs*340/1000,'s-','LineWidth',1.2);
plot(1:4,medianTofMs*345/1000,'^-','LineWidth',1.2);
xticks(1:4);grid on;xlabel('Base station');ylabel('Slant distance (m)');
legend('At stated target','From TOF, c=340','From TOF, c=345','Location','northwest');
title('Geometry and waveform ranges');
sgtitle('Unobstructed capture | tag height 0.237 m | fixed correction +0.650 ms');
exportgraphics(fig,fullfile(resultFolder,'无遮挡波形定位核对.png'),'Resolution',150);

fid = fopen(fullfile(resultFolder,'定位核对结果.txt'),'wt','n','UTF-8');
if fid < 0, error('Cannot write position report'); end
cleanup = onCleanup(@() fclose(fid));
fprintf(fid,'无遮挡波形定位核对\n目标位置：(-8.11, 5.04) m；节点高度：0.237 m。\n');
fprintf(fid,'方法：复现节点首峰包络阈值检测，使用原代码固定补偿 +0.650 ms；各基站多帧TOF取中位数，再以四基站斜距解算XY。\n');
fprintf(fid,'目标位置仅用于对照，未用于选择峰值、调整补偿或作为解算初值。\n');
fprintf(fid,'基站, 完整帧数, 补偿后TOF中位数(ms), 最大峰时间中位数(ms), 目标几何斜距(m)\n');
for bs=1:4
    fprintf(fid,'%d, %d, %.4f, %.4f, %.4f\n',bs,frameCounts(bs),medianTofMs(bs),medianGlobalMs(bs),targetDistances(bs));
end
for k=1:numel(soundSpeeds)
    fprintf(fid,'假设声速 %.0f m/s：XY=(%.4f, %.4f) m，距目标 %.4f m，距离拟合RMS %.4f m。\n', ...
        soundSpeeds(k),estimatedXY(k,1),estimatedXY(k,2),positionErrors(k),rangeRms(k));
end
fprintf(fid,'340 m/s 是接收日志记录的节点启动默认值；实际运行期间按基站更新的声速未记录，不能确认最终使用值。345 m/s 仅作敏感性比较。\n');
fprintf(fid,'固定补偿是否适用于当前硬件仍需独立标定；基站3最大峰较晚，不能将最大幅值峰直接当作首波。\n');
fprintf(fid,'结果支持目标附近的粗略位置核对，目标偏差不是系统已验证的定位精度。\n');

function xy = solveXY(anchors, height, ranges)
xy = mean(anchors(:,1:2),1);
for iteration = 1:40
    delta = xy - anchors(:,1:2);
    distance = sqrt(sum(delta.^2,2)+(height-anchors(:,3)).^2);
    jacobian = delta ./ distance;
    residual = distance - ranges;
    step = (jacobian.'*jacobian + 1e-5*eye(2)) \ (jacobian.'*residual);
    xy = xy - step.';
    if norm(step) < 1e-10, break; end
end
end
