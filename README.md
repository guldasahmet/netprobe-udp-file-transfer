# NetProbe • Reliable file transfer over UDP

A Python implementation of stop-and-wait ARQ with simulated packet loss, CSV event logs and comparative performance plots.

<p align="center">
  <img src="docs/assets/cover.jpg" width="780" alt="Illustration of a lost packet and a retransmission between two devices">
  <br><sub>AI-generated cover illustration</sub>
</p>

## Local transfer

Run the following commands from the repository root with Python 3. The transfer and packet tests use the standard library. The analysis tools also require pandas and Matplotlib.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
```

On Windows PowerShell, activate the environment with `.venv/Scripts/Activate.ps1`. Start the receiver in one terminal and the sender in a second terminal.

```bash
# Terminal 1
python server.py --host 127.0.0.1 --port 9000 --log logs/server.csv
```

```bash
# Terminal 2
python client.py --host 127.0.0.1 --port 9000 --file test_files/test.txt --log logs/client.csv
```

The receiver writes the reconstructed file to `received_files/`. Keep the two logs separate to avoid concurrent writes to the same CSV file. Use a local test environment and sample data.

## Experiment design

The [experiment runner](run_experiments.py) starts a local receiver for each scenario and generates a 50 KiB sample file if one is missing. Seven scenarios vary one parameter at a time.

| Variable | Values | Baseline |
| --- | --- | --- |
| Payload size | 512, 1024, 4096 bytes | 1024 bytes |
| Acknowledgment timeout | 0.2, 0.5, 1.0 s | 0.5 s |
| Simulated loss setting | 0%, 10%, 20% | 0% |

```bash
python run_experiments.py --all
python analyze.py --log logs/client.csv
```

The runner passes the loss setting to both endpoints. Treat it as a configuration parameter when interpreting the observed retransmission rate. Compare goodput, round-trip time and retransmissions across runs. Localhost measurements describe a controlled experiment.

## Transfer protocol

Each data packet requires an acknowledgment before the next chunk can be sent. If an acknowledgment times out, the sender retries the chunk. Sequence numbers let the receiver acknowledge duplicates without appending the same payload twice.

| Header field | Bytes | Purpose |
| --- | ---: | --- |
| Packet type | 1 | DATA, ACK, FIN or FIN_ACK |
| Sequence number | 4 | Identify the chunk |
| Total packets | 4 | Check transfer completeness |
| Payload checksum | 32 | SHA-256 digest of the payload |
| Payload length | 4 | Number of payload bytes following the header |

The fixed header occupies 45 bytes in network byte order. The receiver checks the assembled file against the final digest.

[Client](client.py) · [Server](server.py) · [Packet tests](tests/test_packets.py) · [Analysis](analyze.py) · [Original course report template in Turkish](docs/rapor_taslagi.md)

Computer Networks course project · Group 46 · Ahmet Güldaş
