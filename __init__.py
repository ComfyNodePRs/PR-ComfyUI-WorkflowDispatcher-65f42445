# SPDX-License-Identifier: GPL-3.0-only
from .dispatcher import WorkflowDispatcher

NODE_CLASS_MAPPINGS = {"WorkflowDispatcher": WorkflowDispatcher}
NODE_DISPLAY_NAME_MAPPINGS = {"WorkflowDispatcher": "Workflow Dispatcher"}

__all__ = ["NODE_CLASS_MAPPINGS", "NODE_DISPLAY_NAME_MAPPINGS"]
