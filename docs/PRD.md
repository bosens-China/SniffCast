# SniffCast 产品决策

## YouTube 投屏

悬浮遥控器顶部显示电视上报的播放状态。标题下方显示网关的缓存量和速度。电视可能仍在缓冲，即使网关已经缓存了几分钟的视频。

- 投屏时网关立即向电视发出播放指令。HLS 分片写完即可交付，起播没有最低缓存秒数要求。单片最多等 45 秒，电视也可能自行提前断开。
- 网关按最后一次请求的分片之后连续可用的分片数估算缓存，每片按 10 秒计算。领先约 18 片后暂停预取。电视可以继续读取已缓存的分片，请求下一个未缓存的分片时恢复预取。
- 缓存速度显示最近 3 秒网关处理音视频数据的平均速率。HLS 按压缩音视频包的字节数计算，MKV 按写入预取队列的数据量计算。没有新数据时显示 0 B/s。预取暂停时保留速度并说明状态。

相关实现见[网关分片交付](../apps/gateway/backend/youtube_engine.py)、[音视频包统计](../apps/gateway/backend/youtube_packets.py)和[悬浮遥控器](../apps/extension/src/components/floating/FloatingRemote.tsx)。分片发布和包大小字段见 FFmpeg 的 [HLS](https://ffmpeg.org/ffmpeg-formats.html#hls-2) 和 [framecrc](https://ffmpeg.org/ffmpeg-formats.html#framecrc) 文档。
