@echo off
setlocal
echo === Worker ===
wsl -d Ubuntu-24.04 -- docker ps --format "{{.Names}}  {{.Status}}" --filter name=podcastark-dev-worker
wsl -d Ubuntu-24.04 -- docker stats --no-stream --format "CPU={{.CPUPerc}}  MEM={{.MemUsage}}" podcastark-dev-worker
echo.
echo === Batch2 episode status ===
wsl -d Ubuntu-24.04 -- docker exec podcastark-dev-mysql mysql -upodcastark -ppodcastark podcastark -e "SELECT status, COUNT(*) AS count FROM episodes e JOIN podcasts p ON p.id=e.podcast_id WHERE p.category IN ('health','film','literature') GROUP BY status ORDER BY status;"
echo.
echo === Current transcribe job ===
wsl -d Ubuntu-24.04 -- docker exec podcastark-dev-mysql mysql -upodcastark -ppodcastark podcastark -e "SELECT TIMESTAMPDIFF(MINUTE, j.started_at, NOW()) AS running_min, e.podcast_id, LEFT(e.title, 60) AS title FROM processing_jobs j JOIN episodes e ON e.id=j.episode_id JOIN podcasts p ON p.id=e.podcast_id WHERE p.category IN ('health','film','literature') AND j.job_type='TRANSCRIBE' AND j.status='RUNNING' ORDER BY j.started_at;"
echo.
echo === Transcript segments written (batch2) ===
wsl -d Ubuntu-24.04 -- docker exec podcastark-dev-mysql mysql -N -B -upodcastark -ppodcastark podcastark -e "SELECT COUNT(*) AS segments FROM segments s JOIN episodes e ON e.id=s.episode_id JOIN podcasts p ON p.id=e.podcast_id WHERE p.category IN ('health','film','literature');"
echo.
echo === Worker log (last 4 lines) ===
wsl -d Ubuntu-24.04 -- docker logs --tail 4 podcastark-dev-worker
echo.
echo === Auto-cluster watcher (last 6 lines) ===
wsl -d Ubuntu-24.04 -- tail -n 6 /mnt/c/Users/Acer/codes/PodcastArk/data/logs/batch2_cluster.log
endlocal