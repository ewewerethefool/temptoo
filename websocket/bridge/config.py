#!/usr/bin/env python3
"""Configuration management for the bridge."""

import os
import yaml
from pathlib import Path
from typing import Any, Dict


class Config:
    """Bridge configuration loader and accessor."""
    
    def __init__(self, config_path: str = None):
        if config_path is None:
            # Default to config.yaml in parent directory
            config_path = Path(__file__).parent.parent / "config.yaml"
        
        self.config_path = Path(config_path)
        self._config: Dict[str, Any] = {}
        self.load()
    
    def load(self):
        """Load configuration from YAML file."""
        if not self.config_path.exists():
            raise FileNotFoundError(f"Config file not found: {self.config_path}")
        
        with open(self.config_path) as f:
            self._config = yaml.safe_load(f)
    
    def get(self, key: str, default: Any = None) -> Any:
        """Get config value by dot-notation key (e.g., 'websocket.port')."""
        keys = key.split('.')
        value = self._config
        for k in keys:
            if isinstance(value, dict):
                value = value.get(k)
                if value is None:
                    return default
            else:
                return default
        return value
    
    @property
    def websocket(self) -> Dict[str, Any]:
        return self._config.get('websocket', {})
    
    @property
    def database(self) -> Dict[str, Any]:
        return self._config.get('database', {})
    
    @property
    def logging(self) -> Dict[str, Any]:
        return self._config.get('logging', {})
    
    @property
    def health(self) -> Dict[str, Any]:
        return self._config.get('health', {})
    
    @property
    def basen(self) -> Dict[str, Any]:
        return self._config.get('basen', {})
    
    @property
    def magnum(self) -> Dict[str, Any]:
        return self._config.get('magnum', {})
    
    @property
    def metrics(self) -> Dict[str, Any]:
        return self._config.get('metrics', {})


# Global config instance
_config = None

def get_config(config_path: str = None) -> Config:
    """Get or create global config instance."""
    global _config
    if _config is None or config_path is not None:
        _config = Config(config_path)
    return _config
