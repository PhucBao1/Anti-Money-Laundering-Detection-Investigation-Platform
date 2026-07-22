from feast import Entity

# One entity, not two. The old repo had `sender_account` and `receiver_account`
# entities, which forced every feature view to pick a side and made the receiver's
# history unreachable from a sender-keyed lookup. An account is an account: the
# same node appears as the sender of one transaction and the receiver of the next,
# and the model needs both halves of its history.
#
# The join key is the graph node "<bank>_<account>". Account numbers repeat across
# banks in this dataset, so keying on the account number alone merges distinct
# accounts into one row of features.
account = Entity(
    name="account",
    join_keys=["account"],
    description="Graph node: bank code and account number, joined by underscore",
)
