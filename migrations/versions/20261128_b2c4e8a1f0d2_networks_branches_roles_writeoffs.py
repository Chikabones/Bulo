"""Сети и филиалы, пять ролей пользователей, списания

Что меняется (с сохранением данных):
  • новая таблица networks; существующие кофейни попадают в группу «Одиночные кофейни»;
  • partners → branches (+ network_id, контактное лицо теперь необязательно);
  • users: роли admin → director, partner → branch_staff; partner_id → branch_id, + network_id;
  • orders: partner_id → branch_id;
  • новая таблица write_offs (списания).

На SQLite изменения столбцов выполняются «пакетно» (пересоздание таблицы), на PostgreSQL —
обычными ALTER TABLE. Внешние ключи на время миграции отключаются в migrations/env.py.

Revision ID: b2c4e8a1f0d2
Revises: 6f1666317cd6
Create Date: 2026-11-28
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b2c4e8a1f0d2"
down_revision: Union[str, None] = "6f1666317cd6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

ROLES = "'director', 'deputy', 'workshop', 'network_manager', 'branch_staff'"
SCOPE = (
    "(role IN ('director', 'deputy', 'workshop') AND network_id IS NULL AND branch_id IS NULL) OR "
    "(role = 'network_manager' AND network_id IS NOT NULL AND branch_id IS NULL) OR "
    "(role = 'branch_staff' AND network_id IS NOT NULL AND branch_id IS NOT NULL)"
)
ACTIVE = sa.text("status != 'cancelled'")


def upgrade() -> None:
    # ---------- 1. Сети ----------
    op.create_table(
        "networks",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("contact_person", sa.String(length=120), nullable=True),
        sa.Column("phone", sa.String(length=32), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("kind IN ('chain', 'independent')", name=op.f("ck_networks_kind_valid")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_networks")),
        sa.UniqueConstraint("name", name=op.f("uq_networks_name")),
    )
    conn = op.get_bind()
    has_partners = conn.execute(sa.text("SELECT COUNT(*) FROM partners")).scalar() > 0
    if has_partners:
        # Все кофейни, созданные до появления сетей, становятся «одиночными»
        conn.execute(sa.text(
            "INSERT INTO networks (id, name, kind, is_active, created_at, updated_at) "
            "VALUES (1, 'Одиночные кофейни', 'independent', 1, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
        ))

    # ---------- 2. Кофейни → филиалы ----------
    op.rename_table("partners", "branches")
    with op.batch_alter_table("branches") as b:
        b.add_column(sa.Column("network_id", sa.Integer(), nullable=True))
        b.alter_column("contact_person", existing_type=sa.String(length=120), nullable=True)
        b.drop_constraint(op.f("uq_partners_name"), type_="unique")
    conn.execute(sa.text("UPDATE branches SET network_id = 1"))
    with op.batch_alter_table("branches") as b:
        b.alter_column("network_id", existing_type=sa.Integer(), nullable=False)
        b.create_foreign_key(op.f("fk_branches_network_id_networks"), "networks", ["network_id"], ["id"],
                             ondelete="RESTRICT")
        b.create_unique_constraint(op.f("uq_branches_network_name"), ["network_id", "name"])
        b.create_index(op.f("ix_branches_network_id"), ["network_id"], unique=False)

    # ---------- 3. Пользователи ----------
    with op.batch_alter_table("users") as b:
        b.drop_constraint(op.f("ck_users_role_valid"), type_="check")
        b.drop_constraint(op.f("ck_users_partner_link"), type_="check")
        b.drop_constraint(op.f("fk_users_partner_id_partners"), type_="foreignkey")
        b.drop_index("ix_users_partner_id")
        b.alter_column("partner_id", new_column_name="branch_id", existing_type=sa.Integer())
        b.alter_column("role", existing_type=sa.String(length=16), type_=sa.String(length=20))
        b.add_column(sa.Column("network_id", sa.Integer(), nullable=True))
        b.add_column(sa.Column("phone", sa.String(length=32), nullable=True))
        b.add_column(sa.Column("created_by_id", sa.Integer(), nullable=True))
    conn.execute(sa.text("UPDATE users SET role = 'director' WHERE role = 'admin'"))
    conn.execute(sa.text("UPDATE users SET role = 'branch_staff', network_id = 1 WHERE role = 'partner'"))
    with op.batch_alter_table("users") as b:
        b.create_check_constraint("role_valid", f"role IN ({ROLES})")
        b.create_check_constraint("scope_valid", SCOPE)
        b.create_foreign_key(op.f("fk_users_branch_id_branches"), "branches", ["branch_id"], ["id"],
                             ondelete="RESTRICT")
        b.create_foreign_key(op.f("fk_users_network_id_networks"), "networks", ["network_id"], ["id"],
                             ondelete="RESTRICT")
        b.create_foreign_key(op.f("fk_users_created_by_id_users"), "users", ["created_by_id"], ["id"],
                             ondelete="SET NULL")
        b.create_index(op.f("ix_users_branch_id"), ["branch_id"], unique=False)
        b.create_index(op.f("ix_users_network_id"), ["network_id"], unique=False)

    # ---------- 4. Заказы ----------
    with op.batch_alter_table("orders") as b:
        b.drop_index("uq_orders_partner_date_active")
        b.drop_index("ix_orders_partner_id")
        b.drop_constraint(op.f("fk_orders_partner_id_partners"), type_="foreignkey")
        b.alter_column("partner_id", new_column_name="branch_id", existing_type=sa.Integer(), nullable=False)
    with op.batch_alter_table("orders") as b:
        b.create_foreign_key(op.f("fk_orders_branch_id_branches"), "branches", ["branch_id"], ["id"],
                             ondelete="RESTRICT")
        b.create_index(op.f("ix_orders_branch_id"), ["branch_id"], unique=False)
        b.create_index("uq_orders_branch_date_active", ["branch_id", "delivery_date"], unique=True,
                       sqlite_where=ACTIVE, postgresql_where=ACTIVE)

    # ---------- 5. Списания ----------
    op.create_table(
        "write_offs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("branch_id", sa.Integer(), nullable=False),
        sa.Column("write_off_date", sa.Date(), nullable=False),
        sa.Column("product_id", sa.Integer(), nullable=False),
        sa.Column("product_name", sa.String(length=120), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("reason", sa.String(length=16), nullable=False),
        sa.Column("comment", sa.String(length=300), nullable=True),
        sa.Column("unit_price", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("amount", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("created_by_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("quantity > 0", name=op.f("ck_write_offs_qty_positive")),
        sa.CheckConstraint("reason IN ('unsold', 'expired', 'damaged', 'defect', 'other')",
                           name=op.f("ck_write_offs_reason_valid")),
        sa.ForeignKeyConstraint(["branch_id"], ["branches.id"], name=op.f("fk_write_offs_branch_id_branches"),
                                ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"], name=op.f("fk_write_offs_created_by_id_users"),
                                ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], name=op.f("fk_write_offs_product_id_products"),
                                ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_write_offs")),
    )
    with op.batch_alter_table("write_offs") as b:
        b.create_index(op.f("ix_write_offs_branch_id"), ["branch_id"], unique=False)
        b.create_index("ix_write_offs_date_branch", ["write_off_date", "branch_id"], unique=False)

    # ---------- 6. Проверка целостности (SQLite) ----------
    if conn.dialect.name == "sqlite":
        broken = conn.execute(sa.text("PRAGMA foreign_key_check")).fetchall()
        if broken:
            raise RuntimeError(f"Нарушены внешние ключи после миграции: {broken[:5]}")


def downgrade() -> None:
    # Обратное преобразование ролей и сетей теряет данные (сети, филиалы сетей, списания),
    # поэтому откат не поддерживается: восстановите базу из резервной копии.
    raise NotImplementedError("Откат миграции не поддерживается — восстановите БД из резервной копии")
