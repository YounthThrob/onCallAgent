"""显式 Milvus v2 Schema 迁移脚本（替代启动期危险的自动 drop_collection）

用途：创建带顶层标量字段 `tenant_id` 与 `document_id` 的 `biz_v2` collection，
支持高性能租户过滤与按文档精准删除。仅由运维人员显式执行。
"""

from __future__ import annotations

import argparse
from pymilvus import Collection, CollectionSchema, DataType, FieldSchema, connections, utility

from app.config import config


def create_v2_collection(collection_name: str = "biz_v2", vector_dim: int = 1024) -> None:
    connections.connect(
        alias="default",
        host=config.milvus_host,
        port=str(config.milvus_port),
        timeout=config.milvus_timeout / 1000,
    )
    if utility.has_collection(collection_name):
        print(f"Collection '{collection_name}' already exists; skipping destructive operations.")
        return

    fields = [
        FieldSchema(name="id", dtype=DataType.VARCHAR, max_length=100, is_primary=True),
        FieldSchema(name="tenant_id", dtype=DataType.VARCHAR, max_length=64),
        FieldSchema(name="document_id", dtype=DataType.VARCHAR, max_length=64),
        FieldSchema(name="vector", dtype=DataType.FLOAT_VECTOR, dim=vector_dim),
        FieldSchema(name="content", dtype=DataType.VARCHAR, max_length=8000),
        FieldSchema(name="metadata", dtype=DataType.JSON),
    ]
    schema = CollectionSchema(
        fields=fields,
        description="OnCall v2 tenant-isolated knowledge collection",
        enable_dynamic_field=False,
    )
    col = Collection(name=collection_name, schema=schema, num_shards=2)
    col.create_index(
        field_name="vector",
        index_params={"metric_type": "COSINE", "index_type": "HNSW", "params": {"M": 16, "efConstruction": 200}},
    )
    col.create_index(field_name="tenant_id", index_params={"index_type": "INVERTED"})
    col.create_index(field_name="document_id", index_params={"index_type": "INVERTED"})
    col.load()
    print(f"Successfully created and loaded Milvus v2 collection '{collection_name}' (dim={vector_dim}).")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Create Milvus v2 tenant-isolated collection")
    parser.add_argument("--collection", default="biz_v2")
    parser.add_argument("--dim", type=int, default=1024)
    args = parser.parse_args()
    create_v2_collection(collection_name=args.collection, vector_dim=args.dim)
