#!/usr/bin/env python3
"""Tian Power BMS protocol parser for Basen batteries."""

import struct
import logging
from typing import Dict, Any, Optional

logger = logging.getLogger("bridge.protocols.tian")


class TianProtocol:
    """Parse Tian Power BMS protocol frames."""
    
    # Frame structure constants
    FRAME_START = 0xDD
    FRAME_TYPE_BASIC = 0x03
    FRAME_TYPE_CELLS = 0x04
    
    def __init__(self):
        self.last_basic_data = {}
        self.last_cell_data = {}
    
    @staticmethod
    def _verify_checksum(data: bytes) -> bool:
        """Verify frame checksum (sum of all bytes except last should equal last byte)."""
        if len(data) < 2:
            return False
        calculated = sum(data[:-1]) & 0xFF
        expected = data[-1]
        return calculated == expected
    
    def parse_basic_info(self, data: bytes) -> Optional[Dict[str, Any]]:
        """Parse basic info frame (0x03) - voltages, currents, SOC, temps."""
        if len(data) < 30:
            logger.warning(f"Basic info frame too short: {len(data)} bytes")
            return None
        
        if data[0] != self.FRAME_START or data[1] != self.FRAME_TYPE_BASIC:
            logger.warning(f"Invalid basic info frame header: {data[0]:02x} {data[1]:02x}")
            return None
        
        if not self._verify_checksum(data):
            logger.warning("Basic info frame checksum failed")
            return None
        
        try:
            # Parse according to Tian protocol spec
            pack_voltage = struct.unpack('>H', data[4:6])[0] * 0.01  # V
            pack_current = struct.unpack('>h', data[6:8])[0] * 0.01  # A (signed)
            remaining_capacity = struct.unpack('>H', data[8:10])[0] * 0.01  # Ah
            nominal_capacity = struct.unpack('>H', data[10:12])[0] * 0.01  # Ah
            cycle_count = struct.unpack('>H', data[12:14])[0]
            
            # Production date (day/month/year)
            prod_date_raw = struct.unpack('>H', data[14:16])[0]
            prod_day = prod_date_raw & 0x1F
            prod_month = (prod_date_raw >> 5) & 0x0F
            prod_year = 2000 + ((prod_date_raw >> 9) & 0x7F)
            
            # Balance status (2 bytes, bit per cell)
            balance_status = struct.unpack('>H', data[16:18])[0]
            
            # Protection status (2 bytes of flags)
            protection = struct.unpack('>H', data[18:20])[0]
            
            # Software version
            version = data[20]
            
            # SOC percentage
            soc = data[21]
            
            # FET status
            fet_status = data[22]
            charge_fet = bool(fet_status & 0x01)
            discharge_fet = bool(fet_status & 0x02)
            
            # Cell count
            cell_count = data[23]
            
            # Temperature sensors (NTC count)
            ntc_count = data[24]
            temps = []
            for i in range(min(ntc_count, 3)):  # Max 3 temps in basic frame
                temp_raw = struct.unpack('>H', data[25 + i*2:27 + i*2])[0]
                temp_c = (temp_raw - 2731) / 10.0  # Convert from 0.1K to °C
                temps.append(temp_c)
            
            result = {
                'pack_voltage_v': round(pack_voltage, 2),
                'pack_current_a': round(pack_current, 2),
                'remaining_capacity_ah': round(remaining_capacity, 2),
                'nominal_capacity_ah': round(nominal_capacity, 2),
                'cycle_count': cycle_count,
                'production_date': f"{prod_year}-{prod_month:02d}-{prod_day:02d}",
                'balance_status': balance_status,
                'protection_status': protection,
                'software_version': version,
                'soc_percent': soc,
                'charge_fet_enabled': charge_fet,
                'discharge_fet_enabled': discharge_fet,
                'cell_count': cell_count,
                'ntc_count': ntc_count,
            }
            
            # Add temperature readings
            for i, temp in enumerate(temps):
                result[f'temp_{i+1}_c'] = round(temp, 1)
            
            # Protection flags
            result['protection_flags'] = {
                'cell_overvoltage': bool(protection & 0x0001),
                'cell_undervoltage': bool(protection & 0x0002),
                'pack_overvoltage': bool(protection & 0x0004),
                'pack_undervoltage': bool(protection & 0x0008),
                'charge_overcurrent': bool(protection & 0x0010),
                'discharge_overcurrent': bool(protection & 0x0020),
                'short_circuit': bool(protection & 0x0040),
                'charge_overtemp': bool(protection & 0x0100),
                'charge_undertemp': bool(protection & 0x0200),
                'discharge_overtemp': bool(protection & 0x0400),
                'discharge_undertemp': bool(protection & 0x0800),
            }
            
            self.last_basic_data = result
            return result
            
        except Exception as e:
            logger.error(f"Error parsing basic info: {e}")
            return None
    
    def parse_cell_voltages(self, data: bytes) -> Optional[Dict[str, Any]]:
        """Parse cell voltages frame (0x04)."""
        if len(data) < 6:
            logger.warning(f"Cell voltage frame too short: {len(data)} bytes")
            return None
        
        if data[0] != self.FRAME_START or data[1] != self.FRAME_TYPE_CELLS:
            logger.warning(f"Invalid cell voltage frame header: {data[0]:02x} {data[1]:02x}")
            return None
        
        if not self._verify_checksum(data):
            logger.warning("Cell voltage frame checksum failed")
            return None
        
        try:
            cell_count = data[3]
            
            # Each cell voltage is 2 bytes (big-endian)
            expected_len = 4 + cell_count * 2 + 1  # header + cells + checksum
            if len(data) < expected_len:
                logger.warning(f"Cell voltage frame length mismatch: got {len(data)}, expected {expected_len}")
                return None
            
            voltages = []
            for i in range(cell_count):
                offset = 4 + i * 2
                voltage_mv = struct.unpack('>H', data[offset:offset+2])[0]
                voltage_v = voltage_mv / 1000.0
                voltages.append(round(voltage_v, 3))
            
            # Calculate min/max/average
            if voltages:
                result = {
                    'cell_count': cell_count,
                    'cell_voltages_v': voltages,
                    'min_cell_v': round(min(voltages), 3),
                    'max_cell_v': round(max(voltages), 3),
                    'avg_cell_v': round(sum(voltages) / len(voltages), 3),
                    'delta_v': round(max(voltages) - min(voltages), 3),
                }
                
                self.last_cell_data = result
                return result
            
        except Exception as e:
            logger.error(f"Error parsing cell voltages: {e}")
            return None
        
        return None
    
    def get_metrics(self, frame_type: int, data: bytes) -> Optional[Dict[str, float]]:
        """Parse frame and return flat metric dictionary for broadcasting."""
        if frame_type == self.FRAME_TYPE_BASIC:
            parsed = self.parse_basic_info(data)
            if parsed:
                # Flatten to metric dictionary
                metrics = {}
                for key, value in parsed.items():
                    if isinstance(value, (int, float)):
                        metrics[f"basen.status.{key}"] = value
                    elif key == 'protection_flags' and isinstance(value, dict):
                        for flag, state in value.items():
                            metrics[f"basen.protection.{flag}"] = int(state)
                return metrics
                
        elif frame_type == self.FRAME_TYPE_CELLS:
            parsed = self.parse_cell_voltages(data)
            if parsed:
                metrics = {}
                # Individual cell voltages
                for i, voltage in enumerate(parsed['cell_voltages_v']):
                    metrics[f"basen.cells.cell_{i+1}_v"] = voltage
                # Summary stats
                metrics["basen.cells.min_v"] = parsed['min_cell_v']
                metrics["basen.cells.max_v"] = parsed['max_cell_v']
                metrics["basen.cells.avg_v"] = parsed['avg_cell_v']
                metrics["basen.cells.delta_v"] = parsed['delta_v']
                return metrics
        
        return None
