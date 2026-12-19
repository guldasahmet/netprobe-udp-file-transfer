"""Check UDP packet interoperability without a running server."""
import unittest

import client
import server


class PacketTests(unittest.TestCase):
    def test_data_from_client(self):
        for data in (b"", b"\x00\xff", bytes(range(256)) * 4):
            with self.subTest(length=len(data)):
                raw = client.build_packet(client.PKT_DATA, 1, 3, data)
                packet = server.parse_packet(raw)
                self.assertEqual(packet["sequence_number"], 1)
                self.assertEqual(packet["total_packets"], 3)
                self.assertEqual(packet["payload_length"], len(data))
                self.assertEqual(packet["payload"], data)
                self.assertTrue(server.verify_checksum(packet))

    def test_ack_from_server(self):
        raw = server.build_packet(server.PKT_ACK, 2, 3, b"")
        packet = client.parse_packet(raw)
        self.assertEqual(packet["packet_type"], client.PKT_ACK)
        self.assertEqual(packet["sequence_number"], 2)
        self.assertEqual(packet["payload"], b"")

    def test_short_header_is_ignored(self):
        for module in (client, server):
            with self.subTest(module=module.__name__):
                self.assertIsNone(module.parse_packet(bytes(module.HEADER_SIZE - 1)))
